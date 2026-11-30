"""Compare Open DART index responses with the existing report calculator."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from src.disclosures import fetch, report


COMPANIES = {"00126380": "삼성전자", "00164478": "현대건설"}
YEARS = ("2023", "2024", "2025")
GROUPS = {"M210000": "수익성", "M220000": "안정성", "M230000": "성장성", "M240000": "활동성"}
INDEX_FIELDS = ("reprt_code", "bsns_year", "corp_code", "stock_code", "stlm_dt",
                "idx_cl_code", "idx_cl_nm", "idx_code", "idx_nm", "idx_val",
                "rcept_no", "fs_div", "fs_nm")
COMPARABLE_CODES = {
    "매출액영업이익률": "M211000", "매출액순이익률": "M211200", "매출액총이익률": "M211300",
    "총자산순이익률": "M211500", "자기자본순이익률": "M211550",
    "부채비율": "M221100", "유동비율": "M221200", "당좌비율": "M221300",
    "이자보상배율": "M221600", "비유동장기적합률": "M223300",
    "매출액증가율": "M231000", "영업이익증가율": "M231400", "당기순이익증가율": "M231800",
    "총자산증가율": "M233000", "자기자본증가율": "M233600",
    "총자산회전율": "M241000", "매출채권회전율": "M241100", "재고자산회전율": "M241300",
    "매입채무회전율": "M241400",
}
# Only the two turnover series verified against non-null project results.
OBSERVED_SCALES = {"M241000": 100, "M241300": 100}


def compare(data):
    indices = {(batch["code"], batch["year"], row["idx_code"]): row
               for batch in data["indices"] for row in batch["rows"]}
    result = []
    for code, company in data["project"].items():
        for period in company["periods"]:
            year = str(period["year"])
            for name, index_code in COMPARABLE_CODES.items():
                index = indices.get((code, year, index_code))
                calculated = period["ratios"].get(name, {})
                value = calculated.get("값")
                raw = index.get("idx_val") if index else None
                scale = OBSERVED_SCALES.get(index_code, 1)
                normalized = None
                if raw is not None:
                    try:
                        normalized = Decimal(str(raw).replace(",", "")) / scale
                    except InvalidOperation:
                        pass
                if index is None:
                    status = "API 행 없음"
                elif raw is None:
                    status = "API 값 없음"
                elif normalized is None:
                    status = "API 비수치"
                elif value is None:
                    status = f"프로젝트 산출 제한 · {calculated.get('사유') or '자료 없음'}"
                elif abs(normalized-Decimal(str(value))) <= Decimal("0.0005")/scale:
                    status = "표시 정밀도 내 일치"
                else:
                    status = "값 차이"
                result.append(dict(company=company["company"], year=year, metric=name,
                                   code=index_code, api_raw=raw,
                                   api_normalized=str(normalized) if normalized is not None else None,
                                   project=value, project_reason=calculated.get("사유"), status=status))
    return result


def fetch_indices(task):
    code, year, group = task
    response = fetch("fnlttSinglIndx.json", corp_code=code, bsns_year=year,
                     reprt_code="11011", idx_cl_code=group)
    return dict(company=COMPANIES[code], code=code, year=year, group=group,
                status=response.get("status","013"),
                rows=[{key:row[key] for key in INDEX_FIELDS if key in row}
                      for row in response.get("list",[])])


def project_ratios(code, cutoff):
    data = report(code, cutoff)
    if data["scope"] != "연결":
        raise ValueError("프로젝트 조회 결과의 연결 기준 확인 필요")
    wanted = [row for row in data["periods"] if str(row["year"]) in YEARS]
    if {str(row["year"]) for row in wanted} != set(YEARS):
        raise ValueError("프로젝트 조회 결과에 지정 사업연도 누락")
    return dict(company=COMPANIES[code], scope=data["scope"], periods=[
        {key:row[key] for key in ("year", "receipt", "기간", "current", "ratios", "evidence")}
        for row in wanted
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cutoff", type=date.fromisoformat, default=date(2026,11,30))
    parser.add_argument("--snapshot", type=Path, help="Compare a saved response without calling DART.")
    args = parser.parse_args()
    if args.snapshot:
        result = json.loads(args.snapshot.read_text(encoding="utf8"))
    else:
        tasks = [(code, year, group) for code in COMPANIES for year in YEARS for group in GROUPS]
        with ThreadPoolExecutor(max_workers=5) as pool:
            indices = list(pool.map(fetch_indices, tasks))
            # Reuse the exact ingestion, scope, date checks and ratios of the web report.
            project = dict(zip(COMPANIES, pool.map(lambda code: project_ratios(code, args.cutoff), COMPANIES)))
        result = dict(cutoff=args.cutoff.isoformat(), indices=indices, project=project)
    indices = result["indices"]
    result["comparisons"] = compare(result)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    for row in indices:
        print(row["company"], row["year"], GROUPS[row["group"]], row["status"], len(row["rows"]))
    print(f"연결 재무제표·기존 계산 결과 포함. 총 {sum(len(row['rows']) for row in indices)}개 지표 행.")


if __name__ == "__main__":
    main()
