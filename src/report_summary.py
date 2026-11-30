"""Turn the quantitative analysis and filing evidence into report-level findings."""
from .analysis import CAPEX_ACCOUNTS, FCF


def money(value):
    return f"{value/100_000_000:,.1f}억 원"


def industry_analysis(latest, analysis, guide, code, evidence, note_evidence):
    current, prior = latest["current"], analysis["comparison"]
    segment = analysis.get("segment") or {}
    construction = code.startswith(("41", "42"))
    manufacturing = code[:2].isdigit() and 10 <= int(code[:2]) <= 34
    findings, checks = [], []
    locations = list(dict.fromkeys(row["location"] for row in note_evidence if row["topic"] == "부문"))
    if construction:
        backlog = {}
        for row in note_evidence:
            if row["topic"] == "건설계약":
                backlog.setdefault(row["period"], []).append(row)
        shown = {period: rows[0] for period, rows in backlog.items() if len({r["value"] for r in rows}) == 1}
        if "당기" in shown:
            amount = money(shown["당기"]["value"])
            before = f"{money(shown['전기']['value'])}에서 " if "전기" in shown else ""
            transition = f"{before}{amount}으로 바뀌었습니다." if before else f"{amount}입니다."
            findings.append(f"공시된 건설계약 수주잔고는 {transition} 실제 매출 인식과 수금 시점은 착공 및 공정률에 따라 달라집니다.")
            locations.extend(row["location"] for row in shown.values())
        if "계약자산" in current:
            findings.append(f"연결 공시에서 확인한 유동 계약자산은 {money(current['계약자산'])}입니다. "
                            "공사 매출을 인식했어도 청구 요건을 충족하기 전까지 별도로 남는 금액이므로 매출채권과 함께 회수 시점을 확인합니다.")
        checks.append("수주잔고의 착공·청구 일정, 공사원가 추정과 손실충당금, 장기 공사미수금의 회수를 대조합니다.")
        if any("PF" in item["text"] and any(word in item["text"] for word in ("보증", "신용보강")) for item in evidence):
            findings.append("공시에 PF 관련 보증·신용보강이 기재돼 있습니다. 실제 현금 부담은 보증 조건과 이행 여부에 따라 달라집니다.")
        checks.append("PF 약정의 보증 범위, 실행 잔액, 지급 조건과 만기를 확인합니다.")
    if manufacturing:
        if "매출원가" in current and current.get("매출액", 0) > 0:
            ratio = current["매출원가"] / current["매출액"]
            comparison = ""
            if "매출원가" in prior and prior.get("매출액", 0) > 0:
                comparison = f"{prior['매출원가']/prior['매출액']:.1%}에서 "
            transition = f"{comparison}{ratio:.1%}로 바뀌었습니다." if comparison else f"{ratio:.1%}입니다."
            findings.append(f"매출원가율은 {transition} 사업부문 손익과 함께 보면 전사 마진 변화와 부문별 수익성 차이를 확인할 수 있습니다.")
        checks.append("재고 회전과 설비 취득 지출을 부문별 매출·영업손익과 대조합니다. 가동률과 제품 구성의 영향은 공시로 확인합니다.")
    if not checks and guide:
        checks.append(guide[2])
    return dict(segment=segment.get("views", []), current_segment=analysis.get("segment_current", []),
                findings=findings, checks=checks, locations=locations)


def report_summary(latest, analysis, guide):
    current = latest["current"]
    prior = analysis["comparison"]
    profit = current.get("영업이익")
    cash = current.get("영업활동현금흐름")
    fcf = latest["ratios"].get(FCF, {}).get("값")
    debt_ratio = latest["ratios"].get("부채비율", {}).get("값")
    segment = analysis.get("segment")

    def delta(key):
        before, after = prior.get(key), current.get(key)
        return after-before if None not in (before, after) else None

    profit_change = delta("영업이익")
    cash_change = delta("영업활동현금흐름")
    debt_change, equity_change = delta("부채총계"), delta("자본총계")
    strength, burden, relationships, limits = [], [], [], []
    if profit is not None and profit > 0 and profit_change is not None and profit_change > 0:
        strength.append(f"영업이익이 전기보다 {money(profit_change)} 늘었습니다.")
    elif profit is not None and profit < 0:
        burden.append(f"당기에 {money(-profit)}의 영업손실이 발생했습니다.")
    elif profit_change is not None and profit_change < 0:
        burden.append(f"전년보다 영업손익이 {money(-profit_change)} 감소했습니다.")

    if None not in (profit_change, cash_change):
        if profit_change > 0 > cash_change:
            relationships.append(
                f"영업이익은 {money(profit_change)} 늘었지만 영업현금은 {money(-cash_change)} 줄었습니다. "
                "이익 개선과 현금 회수의 흐름이 엇갈려 운전자본 조정과 이자·법인세 지급을 함께 검토해야 합니다."
            )
        elif profit_change > 0 and 0 < cash_change < profit_change:
            relationships.append(
                f"영업이익이 {money(profit_change)} 늘어난 동안 영업현금 증가는 {money(cash_change)}에 그쳤습니다. "
                "현금창출도 개선됐으나 이익 개선만큼 커지지는 않았으며, 차이를 설명하려면 비현금 손익과 수금·지급 시점을 대조해야 합니다."
            )
        elif profit_change < 0 < cash_change:
            relationships.append(
                f"영업손익은 {money(-profit_change)} 감소했고 영업현금은 {money(cash_change)} 증가했습니다. "
                "현금 개선의 지속성은 비현금 조정과 영업 자산·부채 변동을 확인한 뒤 판단할 수 있습니다."
            )
        elif profit_change > 0 and cash_change >= profit_change:
            relationships.append(
                f"영업이익 증가분 {money(profit_change)}과 함께 영업현금도 {money(cash_change)} 늘었습니다. "
                "당기 이익과 현금의 방향은 일치하며, 수금·지급 시점에 따른 영향은 현금흐름 조정 내역에서 확인합니다."
            )

    cash_judgment = "현금창출과 자산 취득 부담을 함께 평가할 자료가 부족합니다."
    if fcf is not None and cash is not None and all(current.get(key) is not None for key in CAPEX_ACCOUNTS):
        capex = sum(abs(current[key]) for key in CAPEX_ACCOUNTS)
        if cash > 0 and fcf > 0:
            strength.append(f"영업현금에서 유형·무형자산 취득 지출을 차감한 후에도 {money(fcf)}이 남았습니다.")
            cash_judgment = "당기 영업현금은 자산 취득을 감당할 수준이었으며, 이 여력이 이어질지는 투자 집행과 다음 기간 영업현금에 달려 있습니다."
            if cash_change is not None and profit_change is not None and 0 < cash_change < profit_change:
                cash_judgment = "자산 취득 후에도 현금이 남았지만, 이익 개선에 비해 영업현금 증가폭이 작아 다음 기간 현금 회수 추세가 중요합니다."
            elif cash_change is not None and cash_change > 0:
                cash_judgment = "영업현금이 확대돼 당기 자산 취득 부담을 감당했습니다. 이 여력의 지속성은 영업 자산·부채 조정과 후속 수금에 달려 있습니다."
        elif cash > 0 and fcf == 0:
            cash_judgment = "당기 영업현금과 확인된 자산 취득 지출이 같아, 자산 취득 후 남는 영업 재원은 없었습니다."
        elif fcf < 0:
            burden.append(f"영업현금에서 자산 취득 지출을 차감한 잔액이 {money(fcf)}입니다.")
            cash_judgment = "영업 및 자산 취득에서 발생한 현금 부족분을 어떤 자금으로 충당했는지 확인해야 투자 부담을 평가할 수 있습니다."
        if all(prior.get(key) is not None for key in CAPEX_ACCOUNTS):
            extra_capex = capex - sum(abs(prior[key]) for key in CAPEX_ACCOUNTS)
            if extra_capex > 0:
                burden.append(f"유형·무형자산 취득 현금지출이 전년보다 {money(extra_capex)} 늘었습니다.")
                if cash_change is not None and cash_change > 0:
                    effect = ("일부를 상쇄했습니다." if extra_capex < cash_change else
                              "전부를 상쇄했습니다." if extra_capex == cash_change else "을 웃돌았습니다.")
                    relationships.append(
                        f"자산 취득 지출 증가분 {money(extra_capex)}은 영업현금 증가분 {money(cash_change)}"
                        f"{'의 ' if extra_capex <= cash_change else ''}{effect} "
                        "영업현금과 투자 후 남는 재원을 함께 봐야 하는 이유입니다."
                    )
    elif fcf is None:
        reason = latest["ratios"].get(FCF, {}).get("사유") or "유형·무형자산 취득 지출 확인 필요"
        limits.append(f"투자 후 잉여현금흐름을 산출할 수 없습니다. {reason}.")
    if cash is not None and cash < 0:
        burden.append(f"영업활동에서 {money(-cash)}이 순유출됐습니다.")
    elif cash is not None and cash > 0 and fcf is None:
        strength.append(f"당기 영업활동에서 {money(cash)}이 순유입됐습니다.")

    stability = "공시된 부채와 자본의 규모를 바탕으로 재무구조를 검토할 수 있습니다."
    if debt_ratio is None:
        stability = "부채비율을 확인할 수 없어 자본 완충력을 판단하기 어렵습니다."
    elif debt_change is not None and equity_change is not None:
        old_debt, old_equity = prior["부채총계"], prior["자본총계"]
        old_debt_ratio = old_debt/old_equity*100 if old_equity > 0 else None
        if old_debt_ratio is not None and debt_change > 0 and equity_change > 0 and debt_ratio < old_debt_ratio:
            relationships.append(
                "부채와 자본이 함께 증가했지만 자본 증가율이 더 높아 부채비율이 낮아졌습니다. "
                "장부상 자본 완충력이 확대된 효과와 부채 절대액 증가에 따른 지급 부담은 구분해 볼 필요가 있습니다."
            )
            stability = "자본 증가로 장부상 부채비율은 개선됐습니다. 차입 부담은 부채의 구성과 실제 만기별 지급액을 확인해야 판단할 수 있습니다."
        elif debt_change > 0:
            burden.append(f"부채총계가 전년보다 {money(debt_change)} 증가했습니다.")
            if old_debt_ratio is not None and debt_ratio > old_debt_ratio:
                relationships.append(
                    f"부채총계는 전년보다 {money(debt_change)} 늘었고, 부채비율은 {old_debt_ratio:.1f}%에서 {debt_ratio:.1f}%로 높아졌습니다. "
                    "장부상 부채 부담이 커진 만큼 영업현금 개선이 실제 상환 여력으로 이어지는지는 만기와 부채 구성을 대조해야 합니다."
                )
                stability = "자본 대비 부채 부담이 커졌습니다. 실제 상환 여력은 차입금과 영업성 부채를 구분해 평가해야 합니다."
                if profit_change is not None and profit_change > 0:
                    stability = "실적이 개선된 기간에도 " + stability

    missing = [key for key in ("이자부차입금", "이자비용", "차입금 만기구조", "가용현금")
               if current.get(key) is None]
    if missing:
        limits.append(f"{', '.join(missing)} 자료가 부족해 실제 원리금 상환 여력 판단에 한계가 있습니다.")
    if segment and segment.get("metric") in ("순매출액", "수익(매출액)", "부문 매출"):
        limits.append("부문별 순매출 변동은 확인했으며, 부문별 영업이익 기여도는 추가 자료가 필요합니다.")
    if not prior:
        limits.append("비교 가능한 전기 수치가 부족해 실적과 재무구조의 변화 방향을 확인하기 어렵습니다.")

    if profit_change is None:
        performance = "비교 가능한 실적이 부족하므로 수익성 추세를 판단하기 어렵습니다."
    elif profit_change > 0:
        performance = "당기 본업 실적은 전기보다 개선됐습니다. 사업별 손익과 비용 변화를 확인해야 개선세의 지속성을 판단할 수 있습니다."
        if segment and segment.get("leading_increase") and segment["metric"] in ("영업이익(손실)", "영업손익"):
            performance = f"본업 실적이 개선된 가운데 공시상 {segment['leading_increase']}의 영업손익 증가가 두드러졌습니다. "
            if guide and guide[0] == "방산·철도 등 수주산업":
                performance += "이 개선세가 이어질지는 후속 수주와 납품 실적을 확인해야 판단할 수 있습니다."
            else:
                performance += "이 부문의 매출과 이익률이 유지되는지가 개선세의 지속성을 판단하는 근거입니다."
        elif analysis["profit_analysis"]:
            performance = "이익 개선이 지속될지는 매출 외형과 함께 마진을 뒷받침한 비용 구조가 유지되는지에 달려 있습니다."
    elif profit_change < 0:
        performance = "당기 영업손익이 약화됐으며, 매출 구성과 비용 부담이 다음 기간에도 이어지는지 살펴볼 필요가 있습니다."
    else:
        performance = "당기 영업손익의 전년 대비 변화가 제한적이며, 수익성 유지 여부는 사업별 매출과 비용 추세에 달려 있습니다."

    industry_check = guide[3] if guide else "사업부문별 매출·영업손익과 주요 비용"
    cash_notes = analysis.get("cash_explanation") or {}
    cash_items = cash_notes.get("adjustment_names") or ["운전자본 조정"]
    monitoring = [
        (industry_check, "본업 실적 개선 또는 약화가 지속되는지 확인합니다."),
        (", ".join([*cash_items, "유형·무형자산 취득 지출"]), "영업현금 조정이 반복되는지와 투자 후 남는 재원을 대조합니다."),
        ("만기별 상환 원금·이자, 사용 제한을 반영한 가용현금", "예상 단기 지급액과 실제 동원 가능한 자금을 비교합니다."),
    ]
    if "계약자산" in current and "매출채권" in current:
        monitoring.insert(0, ("매출채권 회수와 계약자산의 청구 전환",
                              "공사 실적의 회복이 실제 수금과 단기 상환 재원으로 연결되는지 확인합니다."))
    current_debt = current.get("이자부차입금")
    debt_movement = delta("이자부차입금")
    if debt_movement is not None and debt_movement > 0 and cash is not None:
        if cash < 0:
            stability = "영업에서 현금이 유출되는 기간에 이자부차입금도 늘어 내부 현금으로 상환할 여력이 제한적입니다. 만기별 지급 일정과 사용 가능한 현금을 확인해야 합니다."
        else:
            stability += " 이자부차입금 절대액은 늘어 당기 영업현금 여력이 유지되는지와 만기 집중 여부가 중요합니다."
    if cash is not None and cash < 0 and profit is not None and profit > 0:
        cash_judgment = "영업이익은 흑자를 기록했으나, 영업활동에서는 현금이 유출됐습니다. 운전자본의 현금화 여부와 투자 지출을 함께 봐야 합니다."
        burden.insert(0, "장부상 영업이익이 현금 순유입으로 이어지지 않아 수금과 단기 지급 일정의 점검이 중요합니다.")
    elif cash is not None and cash > 0 and fcf is not None and fcf > 0:
        strength.insert(0, "영업에서 확보한 현금으로 확인된 자산 취득 지출을 충당해 추가 자금조달 부담을 완화했습니다.")
    if debt_movement is not None and debt_movement > 0 and current_debt is not None:
        burden.insert(1, "이자부차입금이 늘어났습니다. 영업현금 추세와 차입 만기가 실제 부담을 판단하는 기준입니다.")
    judgment = [performance, cash_judgment, stability]
    if profit_change is not None and profit_change > 0:
        core = ("본업이 흑자로 돌아섰지만, 현금 유출이 이어져 회수 속도가 재무 여력을 좌우합니다."
                if prior.get("영업이익", 0) < 0 < profit and cash is not None and cash < 0 else
                "본업의 수익성이 개선됐습니다. 이익 개선이 투자와 상환을 뒷받침할 만큼 이어지는지는 영업현금과 차입 추세로 확인합니다.")
        if segment and segment.get("leading_increase") and segment["metric"] in ("영업손익", "영업이익(손실)"):
            core = f"공시된 부문 중 {segment['leading_increase']} 손익 개선이 두드러졌습니다. " + core
    else:
        core = f"{performance} {stability}"
    summary = (
        ("핵심 분석 의견", [core], ""),
        ("재무적 강점", strength[:2] or ["확보한 수치에서 뚜렷한 개선 요인을 확인하기 어렵습니다."], "strength"),
        ("재무적 부담 요인", burden[:2] or limits[:1] or ["부채의 구성과 만기별 지급 일정을 추가 확인합니다."], "burden"),
        ("주요 모니터링 사항", [f"{item} · {purpose}" for item, purpose in monitoring[:2]], ""),
    )
    return dict(overview=summary, relationships=relationships, judgment=judgment,
                monitoring=monitoring, limits=limits)
