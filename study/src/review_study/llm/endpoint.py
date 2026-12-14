"""言語モデルの接続先の許可（H1，D70，修士論文5.2）.

質問の候補の生成と埋め込みには，研究室の中のサーバで動く言語モデルを使い，参加者の入力を外部のサービスへ
送らない．設定の誤りで外部へ送ることを防ぐため，送る前に接続先が許可した先かを確かめ，許可していない先には
何も送らない（EndpointNotAllowed）．

許可する先は環境変数 `STUDY_LLM_ALLOWED`（「,」で区切る）で決める．空なら既定の範囲（同じ計算機，研究室の
中のアドレス，`*.local` の名前）だけを許可する．設定した場合は，書いた先だけを許可する（既定の範囲も含める
ときは `private` を書く）．書ける形は次のとおり．

- `private`：既定の範囲（127.0.0.0/8，::1，localhost，10.0.0.0/8，172.16.0.0/12，192.168.0.0/16，fc00::/7，`*.local`）
- IPアドレスかその範囲：`10.1.2.3`，`10.1.0.0/16`
- 名前：`gpu.lab.example.ac.jp`（完全一致），`*.lab.example.ac.jp`（その下の名前）
- 名前とポート：`gpu.lab.example.ac.jp:11434`
- URL：`http://gpu.lab.example.ac.jp:11434`（方式・名前・ポートが一致する場合だけ）

名前の解決（DNS）は行わない．名前で書いた先は名前で許可する．接続先のURLに利用者名やパスワードを含めても，
記録と表示には含めない（sanitize）．サーバ側での外部への転送とログの保存の有無は，ここからは分からないので，
研究室のサーバの設定で確認して記録する．
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from review_study.llm.adapters.base import AdapterError

ENV_NAME = "STUDY_LLM_ALLOWED"
PRIVATE = "private"

PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)
PRIVATE_NAMES = ("localhost",)
PRIVATE_SUFFIXES = (".local",)
DEFAULT_LABEL = "既定（同じ計算機，研究室の中のアドレス 10.0.0.0/8・172.16.0.0/12・192.168.0.0/16・fc00::/7，localhost，*.local）"
SCHEMES = ("http", "https")
_DEFAULT_PORTS = {"http": 80, "https": 443}


class EndpointNotAllowed(AdapterError):
    """許可していない接続先．何も送らずに止める."""


@dataclass(frozen=True)
class Check:
    url: str
    """利用者名とパスワードを除いたURL."""
    host: str
    """記録に残す接続先（方式://名前:ポート）．空はURLとして読めない."""
    allowed: bool
    reason: str


def parse_allowed(raw: str | None) -> tuple[str, ...]:
    """`STUDY_LLM_ALLOWED` の値を項目に分ける．空なら空（既定の範囲）."""
    return tuple(part.strip() for part in (raw or "").split(",") if part.strip())


def _parts(url: str) -> tuple[str, str, int | None]:
    split = urlsplit(url.strip())
    host = (split.hostname or "").rstrip(".").lower()
    try:
        port = split.port
    except ValueError:
        port = None
    return split.scheme.lower(), host, port


def sanitize(url: str) -> str:
    """URLから利用者名とパスワード，問い合わせとフラグメントを除く."""
    split = urlsplit(url.strip())
    if not split.hostname:
        return url.split("@")[-1] if "@" in url else url
    netloc = split.hostname if ":" not in split.hostname else f"[{split.hostname}]"
    try:
        port = split.port
    except ValueError:
        port = None
    if port is not None:
        netloc += f":{port}"
    return f"{split.scheme}://{netloc}{split.path}".rstrip("/")


def host_of(url: str) -> str:
    """記録に残す接続先（方式://名前:ポート）．利用者名・パスワード・パスを含めない."""
    scheme, host, port = _parts(url)
    if not host:
        return ""
    shown = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown}" + (f":{port}" if port is not None else "")


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _private(host: str) -> bool:
    ip = _ip(host)
    if ip is not None:
        return any(ip in net for net in PRIVATE_NETWORKS if net.version == ip.version)
    return host in PRIVATE_NAMES or any(
        host.endswith(s) and len(host) > len(s) for s in PRIVATE_SUFFIXES
    )


def _matches(entry: str, scheme: str, host: str, port: int | None) -> bool:
    entry = entry.strip()
    if entry.lower() == PRIVATE:
        return _private(host)
    if "://" in entry:
        e_scheme, e_host, e_port = _parts(entry)
        if not e_host or e_scheme != scheme or e_host != host:
            return False
        return (e_port or _DEFAULT_PORTS.get(e_scheme)) == (
            port or _DEFAULT_PORTS.get(scheme)
        )
    if "/" in entry:
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            return False
        ip = _ip(host)
        return ip is not None and ip.version == net.version and ip in net
    name, e_port = entry.lower(), None
    if name.count(":") == 1:
        name, _, raw_port = name.partition(":")
        if not raw_port.isdigit():
            return False
        e_port = int(raw_port)
    name = name.strip("[]").rstrip(".")
    if e_port is not None and e_port != (port or _DEFAULT_PORTS.get(scheme)):
        return False
    ip, e_ip = _ip(host), _ip(name)
    if e_ip is not None:
        return ip is not None and ip == e_ip
    if name.startswith("*."):
        return host.endswith(name[1:]) and len(host) > len(name) - 1
    return host == name


def check(url: str, allowed: tuple[str, ...] | None = None) -> Check:
    """接続先が許可した先か．allowed が空なら既定の範囲（private）で判断する."""
    scheme, host, port = _parts(url)
    clean = sanitize(url)
    if scheme not in SCHEMES or not host:
        return Check(
            clean,
            host_of(url),
            False,
            "URLとして読めない（http か https の接続先を書く）",
        )
    entries = tuple(allowed or ()) or (PRIVATE,)
    hit = next((e for e in entries if _matches(e, scheme, host, port)), None)
    if hit is None:
        where = (
            DEFAULT_LABEL
            if not allowed
            else f"{ENV_NAME} に書いた先（{', '.join(entries)}）"
        )
        return Check(
            clean,
            host_of(url),
            False,
            f"許可した接続先ではない．許可しているのは{where}",
        )
    label = DEFAULT_LABEL if hit.lower() == PRIVATE else hit
    return Check(clean, host_of(url), True, f"許可した接続先（{label}）")


def require(
    url: str, allowed: tuple[str, ...] | None = None, *, what: str = "言語モデル"
) -> Check:
    """許可していない接続先なら EndpointNotAllowed を出す．何も送らない."""
    result = check(url, allowed)
    if not result.allowed:
        raise EndpointNotAllowed(
            f"{what}の接続先 {result.url} には送らない：{result.reason}．研究室のサーバの接続先を STUDY_BASE_URL"
            f"（埋め込みは STUDY_EMBED_BASE_URL）に設定し，必要なら {ENV_NAME} で許可する（`study llm check` で確かめる）"
        )
    return result
