"""実験の操作と入力のエラー．WebとCLIは同じ例外を扱う．"""

from __future__ import annotations


class TrialError(ValueError):
    pass
