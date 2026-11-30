"""연간 계정과 지표에서 확인되는 변화, 의미, 후속 검토 사항."""
from datetime import date
from .analysis import CAPEX_ACCOUNTS, FCF, FCF_MARGIN


def annual_pair(periods):
    if len(periods) < 2:
        return False
    previous, latest = periods[-2:]
    try:
        a, b = map(date.fromisoformat, previous["기간"].split(" ~ "))
        c, d = map(date.fromisoformat, latest["기간"].split(" ~ "))
    except (ValueError, KeyError):
        return False
    return (c-b).days == 1 and abs(((b-a)-(d-c)).days) <= 1


def analyze_notes(evidence):
    groups = {}
    for row in evidence:
        key = (row["topic"], row.get("metric"), row["name"])
        groups.setdefault(key, {}).setdefault(row["period"], []).append(row)

    changes = {}
    for (topic, metric, name), pair in groups.items():
        if len(pair.get("당기", [])) == len(pair.get("전기", [])) == 1:
            current, previous = pair["당기"][0], pair["전기"][0]
            changes.setdefault((topic, metric), []).append(
                (current["value"] - previous["value"], name, current["location"], previous["location"])
            )

    def describe(rows):
        return ", ".join(f"{name}({delta/1e8:+,.1f}억 원)" for delta, name, _, _ in rows)

    def locations(rows):
        return list(dict.fromkeys(location for _, _, current, previous in rows for location in (current, previous)))

    segment = None
    for metric in ("영업이익(손실)", "영업손익", "순매출액", "수익(매출액)"):
        rows = changes.get(("부문", metric), [])
        positive = sorted((row for row in rows if row[0] > 0), reverse=True)[:2]
        negative = sorted(row for row in rows if row[0] < 0)[:1]
        if positive or negative:
            parts = []
            if positive:
                parts.append(f"{describe(positive)}에서 {metric}이 증가했습니다.")
            if negative:
                parts.append(f"{describe(negative)}에서는 {metric}이 감소했습니다.")
            if metric in ("순매출액", "수익(매출액)"):
                parts.append("부문별 영업이익 기여도를 판단하려면 대응되는 부문 영업손익이 필요합니다.")
            segment = dict(text=" ".join(parts), locations=locations(positive+negative), metric=metric,
                           leading_increase=positive[0][1] if positive else None)
            break

    cash = None
    rows = changes.get(("영업현금", None), [])
    positive = max((row for row in rows if row[0] > 0), default=None)
    negative = min((row for row in rows if row[0] < 0), default=None)
    selected = [row for row in (positive, negative) if row]
    if selected:
        parts = []
        if positive:
            parts.append(f"당기·전기 금액을 대조한 영업현금 조정 항목 중 {describe([positive])}의 가산 효과가 가장 컸습니다.")
        if negative:
            parts.append(f"{describe([negative])}은 반대 방향으로 작용했습니다." if positive
                         else f"{describe([negative])}의 전년 대비 차감 효과가 가장 컸습니다.")
        parts.append("이 금액은 주석상 조정액의 변동입니다. 영업활동현금흐름 전체의 변화를 설명할 때는 나머지 조정과 실제 이자·법인세 지급도 함께 봅니다.")
        cash = dict(text=" ".join(parts), locations=locations(selected),
                    adjustment_names=[row[1] for row in selected])
    return segment, cash


def commentary(periods, rules, financial_evidence=(), guide=None):
    latest = periods[-1]
    previous = periods[-2] if annual_pair(periods) else {}
    year = latest["year"]
    prior_year = previous.get("year")
    current = latest["current"]
    original_prior = previous.get("current", {})
    prior = {**original_prior, **latest.get("comparative", {})} if previous else {}
    comparison_basis = ""
    comparisons = {}
    if previous:
        for account in ("매출액", "영업이익"):
            metric = latest["ratios"].get(f"{account}증가율", {})
            value = metric.get("입력", {}).get(f"전기 {account}")
            if value is not None and metric.get("사유") != "비교 기간 불일치":
                comparisons[account] = int(value)
        if len(comparisons) == 2:
            prior.update(comparisons)
            if any(prior[key] != original_prior.get(key) for key in comparisons):
                comparison_basis = (f"매출과 영업손익의 전년 비교에는 {year}년 사업보고서 비교열을 적용했습니다. "
                                    f"아래 3개년 표는 각 연도 당시 공시 금액을 보여줍니다.")

    def ratio(p, key):
        if p is previous and key == "매출액영업이익률" and len(comparisons) == 2 and prior["매출액"] > 0:
            return prior["영업이익"] / prior["매출액"] * 100
        return p.get("ratios", {}).get(key, {}).get("값")

    def money(n):
        return f"{n/100_000_000:,.1f}억 원"

    def change(n, up, down, flat):
        return up if n > 0 else down if n < 0 else flat

    def trend(key):
        old = prior.get(key, ratio(previous, key))
        new = current.get(key, ratio(latest, key))
        return new - old if old is not None and new is not None else None

    def moves(key, direction):
        delta = trend(key)
        return delta is not None and delta * direction > 0

    categories = [
        ("성장성","매출액증가율","매출 확대 속도가 빨라졌습니다.","매출 성장률이 낮아졌습니다.","사업부문별 매출을 비교해 외형 변화를 주도한 부문을 확인하세요."),
        ("수익성","매출액영업이익률","매출 1원당 남기는 영업손익이 늘었습니다.","매출 1원당 남기는 영업손익이 줄었습니다.","매출원가와 판매관리비의 매출 대비 비중을 확인하세요."),
        ("안정성","부채비율","자본 대비 부채 부담이 커졌습니다.","자본 대비 부채 부담이 줄었습니다.","차입금 주석에서 이자부채 규모와 만기 집중 여부를 확인하세요."),
        ("유동성","유동비율","유동부채 대비 유동자산의 장부상 여유가 커졌습니다.","유동부채 대비 유동자산의 장부상 여유가 줄었습니다.","현금 사용 제한과 매출채권 회수 시점을 단기 만기 일정과 대조하세요."),
        ("활동성","총자산회전율","평균 자산 1원당 매출이 늘었습니다.","평균 자산 1원당 매출이 줄었습니다.","설비 취득·처분 시점과 매출 인식 시점을 함께 확인하세요."),
    ]
    notes = []
    for title,key,up,down,question in categories:
        old,new = ratio(previous,key),ratio(latest,key)
        unit = "회" if title=="활동성" else "%"
        decimals = 2 if unit=="회" else 1
        if new is None:
            reason = latest["ratios"].get(key,{}).get("사유") or "입력 계정 확인 필요"
            observation = f"{year}년 {key} 산출 보류 · {reason}."
            meaning = ""
        elif old is None:
            observation = f"{year}년 {key}은 {new:.{decimals}f}{unit}입니다. 비교 가능한 전기 지표가 없습니다."
            meaning = ""
        else:
            delta = new-old
            rounded = round(delta,decimals)
            movement = change(rounded,"상승","하락","유지")
            observation = f"{key}은 {prior_year}년 {old:.{decimals}f}{unit}에서 {year}년 {new:.{decimals}f}{unit}로, {abs(delta):.{decimals}f}{'회' if unit=='회' else '%p'} {movement}했습니다."
            meaning = change(rounded,up,down,"표시 정밀도에서 변화가 작습니다.")
            if title=="성장성" and new<0:
                meaning = "매출 감소 폭이 축소됐습니다." if rounded>0 else "전년보다 매출이 줄었습니다."
        notes.append(dict(title=title,key=key,observation=observation,meaning=meaning,question=question))

    for title, keys in (
        ("안정성", ("차입금의존도", "이자보상배율", "영업현금흐름/평균차입금")),
        ("활동성", ("매출채권회전율", "매출채권회수일수")),
    ):
        note = next(item for item in notes if item["title"] == title)
        metrics = [
            f"{key} {value:,.2f}{latest['ratios'][key]['단위']}"
            for key in keys if (value := ratio(latest, key)) is not None
        ]
        if metrics:
            note["observation"] += f" {year}년 " + " · ".join(metrics) + "."
    if guide and guide[0] == "건설":
        next(item for item in notes if item["title"] == "활동성")["question"] += (
            " 매출채권 회수일수에는 미청구 계약자산이 포함되지 않아 전체 공사대금 회수기간을 나타내지 않습니다."
        )

    statements = [comparison_basis] if comparison_basis else []
    for label,keys in [("재무상태",("자산총계","부채총계","자본총계")),("손익",("매출액","영업이익","당기순이익")),("현금흐름",("영업활동현금흐름","투자활동현금흐름","재무활동현금흐름"))]:
        changes = [(k,current[k]-prior[k]) for k in keys if k in current and k in prior]
        if changes:
            k,diff = max(changes,key=lambda pair: abs(pair[1]))
            statements.append(f"{label} · 비교 항목 중 절대 증감액이 가장 큰 계정은 {k}입니다. {prior_year}년 {money(prior[k])}에서 {year}년 {money(current[k])}으로 바뀌었습니다.")
    cash,net = current.get("영업활동현금흐름"),current.get("당기순이익")
    risk = "영업현금흐름과 순이익 중 비교에 필요한 계정이 누락되어 이익의 현금 전환을 판단하기 어렵습니다."
    follow = "현금흐름표의 운전자본 조정과 비현금 손익을 대조하세요."
    if cash is not None and net is not None:
        gap = cash-net
        risk = f"{year}년 영업현금흐름은 {money(cash)}, 순이익은 {money(net)}입니다. "
        if cash<0<net:
            risk += "이익이 발생했지만 영업활동에서는 현금이 유출됐습니다."
        elif gap:
            risk += f"영업현금흐름이 순이익보다 {money(abs(gap))} {'큽니다' if gap>0 else '작습니다'}."
        else:
            risk += "두 금액이 일치합니다."
    if all(k in current and k in prior for k in ("영업이익","영업활동현금흐름")):
        a = current["영업이익"]-prior["영업이익"]
        b = cash-prior["영업활동현금흐름"]
        if a*b<0:
            risk += f" 전년 대비 영업손익({money(a)})과 영업현금흐름({money(b)})의 방향이 엇갈렸습니다."
    if "재고자산" in prior and "재고자산" in current:
        diff = current["재고자산"]-prior["재고자산"]
        follow += f" 재고 장부금액의 전년 대비 변화({money(diff)})가 실제 현금 조정에 얼마나 반영됐는지 확인할 수 있습니다."
    fcf = ratio(latest, FCF)
    margin_fcf = ratio(latest, FCF_MARGIN)
    funding = "1년 이내 만기도래 원금과 사용 가능한 현금을 확인해야 단기 상환 여력을 판단할 수 있습니다."
    if fcf is None:
        reason = latest["ratios"].get(FCF, {}).get("사유") or "취득 현금지출 확인 필요"
        funding = f"잉여현금흐름 산출 보류 · {reason}. " + funding
    else:
        capex = sum(abs(current[key]) for key in CAPEX_ACCOUNTS)
        balance = f"잉여현금흐름은 {money(fcf)}"
        if margin_fcf is not None:
            balance += f"(매출액의 {margin_fcf:.1f}%)"
        funding = f"{year}년 영업현금에서 유형·무형자산 취득지출 {money(capex)}을 차감했습니다. {balance}입니다. " + funding
        if fcf < 0:
            funding += " 영업현금으로 투자지출을 충당하기 부족했던 금액의 조달 경로를 재무활동현금흐름과 기존 현금 잔액에서 확인하세요."

    def faster_than_sales(key):
        return all(prior.get(k, 0) > 0 and k in current for k in (key, "매출액")) and (
            current[key] * prior["매출액"] > current["매출액"] * prior[key] and moves(key, 1))

    signals = [
        (moves("매출액", 1) and moves("매출액영업이익률", -1), "매출 증가, 영업이익률 하락"),
        (moves("당기순이익", 1) and moves("영업활동현금흐름", -1), "순이익 증가, 영업현금 감소"),
        (faster_than_sales("재고자산") and faster_than_sales("매출채권"), "재고와 채권이 매출보다 빠르게 증가"),
        (moves("영업활동현금흐름", 1) and moves(FCF, -1), "영업현금 증가, FCF 감소"),
        (moves("부채비율", 1) and moves("차입금의존도", -1), "부채비율 상승, 차입금의존도 하락"),
        (moves("유동비율", 1) and cash is not None and cash < 0, "유동비율 상승과 영업현금 유출"),
        (moves("자기자본순이익률", 1) and annual_pair(periods)
         and ratio(previous, "매출액영업이익률") is not None and ratio(latest, "매출액영업이익률") is not None
         and round(trend("매출액영업이익률"), 1) == 0, "ROE 상승, 영업이익률 정체"),
    ]
    signal_metrics = [
        ("매출액", "매출액영업이익률"),
        ("당기순이익", "영업활동현금흐름"),
        ("재고자산", "매출채권", "매출액"),
        ("영업활동현금흐름", FCF),
        ("부채비율", "차입금의존도"),
        ("유동비율", "영업활동현금흐름"),
        ("자기자본순이익률", "매출액영업이익률"),
    ]
    triggered = []
    for (active, title), metrics in zip(signals, signal_metrics):
        rule_key = "유동비율 상승, 현금 부족" if title == signals[5][1] else title
        if active and rule_key in rules:
            changes = [
                f"{key} {trend(key):+.1f}%p" if latest["ratios"].get(key, {}).get("단위") == "%"
                else f"{key} {trend(key)/100_000_000:+,.1f}억 원"
                for key in metrics
            ]
            triggered.append((title, f"{prior_year}년 대비 {year}년 · " + " · ".join(changes), *rules[rule_key]))

    cash_inputs = ("기초현금", "영업활동현금흐름", "투자활동현금흐름", "재무활동현금흐름", "현금 환율변동효과")
    cash_check = "현금 변동 조정 내역을 확인할 수 있는 계정이 부족합니다."
    if all(key in current for key in (*cash_inputs, "기말현금")):
        difference = current["기말현금"] - sum(current[key] for key in cash_inputs)
        cash_check = ("기초현금과 세 활동의 현금흐름, 환율변동효과의 합이 기말현금과 일치합니다."
                      if difference == 0 else f"현금 대사 차이 {money(difference)} · 기타 조정 항목과 공시 원문을 확인하세요.")
    priority = notes[3] if ratio(latest,"유동비율") is not None and ratio(latest,"유동비율")<100 else notes[1]
    margin = ratio(latest, "매출액영업이익률")
    prior_margin = ratio(previous, "매출액영업이익률")
    profit_analysis = ""
    sales_growth = None
    if (previous and (prior.get("매출액") or 0) > 0 and (current.get("매출액") or 0) > 0
            and "영업이익" in current and "영업이익" in prior and None not in (margin, prior_margin)):
        revenue_change = current["매출액"] - prior["매출액"]
        sales_growth = revenue_change / prior["매출액"] * 100
        profit_change = current["영업이익"] - prior["영업이익"]
        scale_effect = revenue_change * prior_margin / 100
        margin_effect = profit_change - scale_effect
        if profit_change:
            profit_analysis = (
                f"영업손익 변동액 {profit_change/1e8:+,.1f}억 원을 전년 영업이익률로 분해하면 "
                f"매출 규모 효과는 {scale_effect/1e8:+,.1f}억 원, 마진 효과는 {margin_effect/1e8:+,.1f}억 원입니다."
            )
            if abs(margin_effect) > abs(scale_effect):
                profit_analysis += " 영업손익 변동에는 마진 변화의 영향이 더 컸습니다."
        cost_change = revenue_change - profit_change
        if revenue_change > 0 and cost_change < 0:
            profit_analysis += (f" 매출이 {money(revenue_change)} 늘어난 동안 영업비용 합계(매출액 − 영업이익)는 "
                                f"{money(-cost_change)} 줄었습니다. 비용별 기여도는 비용 주석 확인이 필요합니다.")
    summary = notes[1]["observation"] + " " + notes[1]["meaning"]
    if None not in (sales_growth, margin, prior_margin):
        movement = change(margin-prior_margin,"높아졌습니다","낮아졌습니다","같았습니다")
        summary = (f"{year}년 매출은 전년 대비 {abs(sales_growth):.1f}% "
                   f"{change(sales_growth,'증가','감소','유지')}했고, 영업이익률은 "
                   f"{prior_margin:.1f}%에서 {margin:.1f}%로 {movement}.")
    balances = [k for k in ("유동자산","유동부채") if k in current and k in prior]
    if len(balances)==2:
        net_working = current["유동자산"]-current["유동부채"]
        prior_working = prior["유동자산"]-prior["유동부채"]
        notes[3]["meaning"] += f" 유동자산과 유동부채의 차액은 {money(prior_working)}에서 {money(net_working)}으로 변했습니다."
    segment, cash_explanation = analyze_notes(financial_evidence)
    if segment:
        notes[0]["meaning"] = segment["text"]
    if profit_analysis:
        notes[1]["meaning"] = profit_analysis
    if cash_explanation:
        notes[3]["question"] = cash_explanation["text"]
    if guide:
        notes[0]["question"] = guide[3]
    return dict(notes=notes,statements=statements,risk=risk,follow=follow,funding=funding,
                priority=priority,summary=summary,triggered=triggered,cash_check=cash_check,
                profit_analysis=profit_analysis,segment=segment,cash_explanation=cash_explanation,
                comparison=prior)
