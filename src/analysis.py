"""동일 공시 범위로 검증된 연간 계정 금액의 재무비율 계산."""
from decimal import Decimal
from fractions import Fraction

FCF = "잉여현금흐름"
FCF_MARGIN = "FCF 마진율"
CAPEX_ACCOUNTS = ("유형자산 취득 현금지출", "무형자산 취득 현금지출")


def calculate(current, opening, previous, *, days, comparable, bok=False, securities=False, source_issues=None):
    """금액 사전의 키는 산식표의 계정명이다. 날짜·공시 범위는 호출자가 검증한다."""
    if type(days) is not int or days <= 0 or type(comparable) is not bool:
        raise ValueError("양수인 사업연도 일수와 비교 가능 여부가 필요합니다.")
    results = {}
    values = {}
    observed = {}
    source_issues = source_issues or {}

    def amount(accounts, key, prefix="당기"):
        raw = accounts.get(key)
        if raw is None:
            issue = source_issues.get(prefix, {}).get(key)
            if issue:
                raise ValueError(f"{prefix} {key} · {issue}")
            raise ValueError(f"{prefix} {key} 누락")
        number = Decimal(str(raw))
        if not number.is_finite():
            raise ValueError(f"{key} 유한한 금액 필요")
        value = Fraction(number)
        observed[f"{prefix} {key}"] = str(raw)
        return value

    def avg(key):
        return (amount(opening, key, "기초") + amount(current, key)) / 2

    def now(key):
        return amount(current, key)

    def positive(value, reason):
        if value <= 0:
            raise ValueError(reason)
        return value

    def growth(key):
        this = now(key)
        last = amount(previous, key, "전기")
        if not comparable:
            raise ValueError("비교 기간 불일치")
        observed["증감액"] = str(this - last)
        if last == 0:
            raise ValueError("전기 금액 0")
        if key in {"영업이익", "당기순이익"}:
            if this < 0 < last:
                raise ValueError("적자전환")
            if last < 0:
                raise ValueError("흑자전환" if this > 0 else "전기 적자")
        return (this / positive(last, "전기 금액 음수") - 1) * 100

    def metric(key):
        if values.get(key) is None:
            raise ValueError(f"{key} 산출 불가 · {results[key]['사유']}")
        observed[key] = str(values[key])
        return values[key]

    def free_cash_flow():
        if securities:
            raise ValueError("증권업에는 제조업식 FCF 적용 보류")
        return now("영업활동현금흐름") - sum(abs(now(key)) for key in CAPEX_ACCOUNTS)

    def record(name, unit, formula, operation, optional=False):
        observed.clear()
        reason = None
        try:
            value = operation()
            if name == "이자보상배율" and value < 0:
                reason = "영업손실"
        except (ValueError, ZeroDivisionError) as error:
            reason = "분모 0" if isinstance(error, ZeroDivisionError) else str(error)
            value = None
        values[name] = value
        results[name] = dict(값=float(value) if value is not None else None,
                             단위=unit, 산식=formula, 선택=optional, 사유=reason,
                             입력=observed.copy())

    record("유동비율", "%", "기말 유동자산 ÷ 기말 유동부채 × 100",
           lambda: now("유동자산") / now("유동부채") * 100)
    record("부채비율", "%", "기말 부채총계 ÷ 기말 자본총계 × 100",
           lambda: now("부채총계") / positive(now("자본총계"), "자본 0 이하") * 100)
    record("차입금의존도", "%", "기말 이자부차입금 ÷ 기말 자산총계 × 100",
           lambda: now("이자부차입금") / positive(now("자산총계"), "자산총계 0 이하") * 100)
    record("이자보상배율", "배", "영업이익 ÷ 이자비용",
           lambda: now("영업이익") / positive(now("이자비용"), "이자비용 0 이하"))
    record("매출액영업이익률", "%", "영업이익 ÷ 매출액 × 100",
           lambda: now("영업이익") / now("매출액") * 100)
    record("매출액순이익률", "%", "당기순이익 ÷ 매출액 × 100",
           lambda: now("당기순이익") / now("매출액") * 100)
    record("총자산순이익률", "%", "당기순이익 ÷ 평균 자산총계 × 100",
           lambda: now("당기순이익") / avg("자산총계") * 100)
    record("자기자본순이익률", "%", "당기순이익 ÷ 평균 자본총계 × 100",
           lambda: now("당기순이익") / positive(avg("자본총계"), "자본 0 이하") * 100)
    record("총자산회전율", "회", "매출액 ÷ 평균 자산총계",
           lambda: now("매출액") / avg("자산총계"))
    record("매출액증가율", "%", "(당기 매출액 ÷ 전기 매출액 − 1) × 100",
           lambda: growth("매출액"))
    record("영업이익증가율", "%", "(당기 영업이익 ÷ 전기 영업이익 − 1) × 100",
           lambda: growth("영업이익"))
    record("총자산증가율", "%", "(당기말 자산총계 ÷ 전기말 자산총계 − 1) × 100",
           lambda: growth("자산총계"))
    record("자기자본증가율", "%", "(당기말 자본총계 ÷ 전기말 자본총계 − 1) × 100",
           lambda: growth("자본총계"))
    record("당기순이익증가율", "%", "(당기순이익 ÷ 전기순이익 − 1) × 100",
           lambda: growth("당기순이익"))
    record("영업현금흐름/매출액", "%", "영업활동현금흐름 ÷ 매출액 × 100",
           lambda: now("영업활동현금흐름") / now("매출액") * 100)
    record("영업현금흐름/당기순이익", "%", "영업활동현금흐름 ÷ 당기순이익 × 100",
           lambda: now("영업활동현금흐름") / positive(now("당기순이익"), "당기순이익 0 이하") * 100)
    record(FCF, "억원", "영업활동현금흐름 − 유형·무형자산 취득 현금지출",
           free_cash_flow)
    record(FCF_MARGIN, "%", "잉여현금흐름 ÷ 매출액 × 100",
           lambda: metric(FCF) / positive(now("매출액"), "매출액 0 이하") * 100)
    record("듀퐁 ROE 분해", "%", "(당기순이익 ÷ 매출액) × (매출액 ÷ 평균 자산총계) × (평균 자산총계 ÷ 평균 자본총계) × 100",
           lambda: (now("당기순이익") / now("매출액")) * (now("매출액") / avg("자산총계")) * (avg("자산총계") / positive(avg("자본총계"), "자본 0 이하")) * 100)
    record("당좌비율", "%", "(기말 유동자산 − 기말 재고자산) ÷ 기말 유동부채 × 100",
           lambda: (now("유동자산") - now("재고자산")) / now("유동부채") * 100, optional=True)
    record("현금비율", "%", "기말 현금및현금성자산 ÷ 기말 유동부채 × 100",
           lambda: now("현금및현금성자산") / now("유동부채") * 100, optional=True)
    record("차입금평균이자율", "%", "산정 대상 차입금에 해당하는 이자비용 ÷ 평균 이자부차입금 × 100",
           lambda: now("산정 대상 차입금에 해당하는 이자비용") / positive(avg("이자부차입금"), "평균 이자부차입금 0 이하") * 100, optional=True)
    record("비유동장기적합률", "%", "기말 비유동자산 ÷ (기말 자본총계 + 기말 비유동부채) × 100",
           lambda: now("비유동자산") / (now("자본총계") + now("비유동부채")) * 100, optional=True)
    record("매출액총이익률", "%", "매출총이익 ÷ 매출액 × 100",
           lambda: now("매출총이익") / now("매출액") * 100, optional=True)
    record("매출채권회전율", "회", "매출액 ÷ 평균 매출채권",
           lambda: now("매출액") / positive(avg("매출채권"), "평균 매출채권 0 이하"), optional=True)
    record("재고자산회전율", "회", "매출원가 ÷ 평균 재고자산",
           lambda: now("매출원가") / avg("재고자산"), optional=True)
    record("매입채무회전율", "회", "매입액 ÷ 평균 매입채무",
           lambda: now("매입액") / positive(avg("매입채무"), "평균 매입채무 0 이하"), optional=True)
    record("매출채권회수일수", "일", "해당 사업연도 일수 ÷ 매출채권회전율",
           lambda: days / positive(metric("매출채권회전율"), "매출채권회전율 0 이하"), optional=True)
    record("재고보유일수", "일", "해당 사업연도 일수 ÷ 재고자산회전율",
           lambda: days / metric("재고자산회전율"), optional=True)
    record("매입채무지급일수", "일", "해당 사업연도 일수 ÷ 매입채무회전율",
           lambda: days / positive(metric("매입채무회전율"), "매입채무회전율 0 이하"), optional=True)
    record("영업순환주기", "일", "재고보유일수 + 매출채권회수일수",
           lambda: metric("재고보유일수") + metric("매출채권회수일수"), optional=True)
    record("현금전환주기", "일", "영업순환주기 − 매입채무지급일수",
           lambda: metric("영업순환주기") - metric("매입채무지급일수"), optional=True)
    record("현금흐름이자보상배율", "배", "이자지급 전 영업활동현금흐름 ÷ 실제 이자지급액",
           lambda: (now("영업활동현금흐름") + now("영업활동에서 차감한 이자지급액")) /
           positive(now("실제 이자지급액"), "실제 이자지급액 0 이하"), optional=True)
    record("유형자산 취득지출 보상비율", "%", "영업활동현금흐름 ÷ 유형자산 취득 현금지출 × 100",
           lambda: now("영업활동현금흐름") / now("유형자산 취득 현금지출") * 100, optional=True)
    record("영업현금흐름/평균차입금", "%", "영업활동현금흐름 ÷ 평균 이자부차입금 × 100",
           lambda: now("영업활동현금흐름") / positive(avg("이자부차입금"), "평균 이자부차입금 0 이하") * 100, optional=True)
    if bok:
        for account in ("재고자산", "매입채무"):
            record(f"{account}회전율(한국은행식)", "회", f"매출액 ÷ 평균 {account}",
                   lambda: now("매출액") / avg(account), optional=True)
    return results
