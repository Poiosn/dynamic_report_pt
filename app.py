from flask import Flask, render_template, request, jsonify, send_file
import pandas as pd
import io, os
from datetime import datetime

app = Flask(__name__, template_folder="templates")

# ====== Change this to your data folder if needed ======
BASE_DIR = "/Users/swapnilgajghate/Selenium Project/OLD_APPS/Monthly Report/Report data files"


# -------------------- helpers --------------------
def resolve_paths_for(month_str, report_type):
    year, month = month_str.split("-")
    hierarchy = os.path.join(BASE_DIR, f"AWC_Hierarchy_{year}_{month}.parquet")
    if not os.path.exists(hierarchy):
        hierarchy = os.path.join(BASE_DIR, f"AWC_Hierarchy_{year}_{month}.csv")

    if report_type == "beneficiary":
        data = os.path.join(BASE_DIR, f"Total_Registered_Beneficiary_{year}_{month}.parquet")
        if not os.path.exists(data):
            data = os.path.join(BASE_DIR, f"Total_Registered_Beneficiary_{year}_{month}.csv")
    else:
        data = os.path.join(BASE_DIR, f"AWC_Staff_STATUS_{year}_{month}.parquet")
        if not os.path.exists(data):
            data = os.path.join(BASE_DIR, f"AWC_Staff_Status_{year}_{month}.csv")

    return data, hierarchy


def load_file_safe(path):
    """Load CSV/Parquet gracefully and normalize column names to lower stripped."""
    if not path or not os.path.exists(path):
        return pd.DataFrame()
    ext = os.path.splitext(path)[-1].lower()
    try:
        if ext == ".parquet":
            df = pd.read_parquet(path)
        else:
            df = pd.read_csv(path, dtype=str)
    except Exception as e:
        print(f"[ERROR] loading {path}: {e}")
        return pd.DataFrame()
    df.columns = df.columns.str.strip().str.lower()
    return df


def filter_common(df, filters):
    """Apply state/district/project/sector filters (exact match)."""
    if df.empty:
        return df
    d = df.copy()
    mapping = [
        ("state", "state_name"),
        ("district", "district_name"),
        ("project", "project_name"),
        ("sector", "sector_name"),
    ]
    for k, col in mapping:
        v = filters.get(k)
        if v:
            d = d[d[col] == v]
    return d


def to_python_native(obj):
    """Recursively convert numpy/pandas scalar values to Python native types for JSON."""
    # dict
    if isinstance(obj, dict):
        return {k: to_python_native(v) for k, v in obj.items()}
    # list
    if isinstance(obj, list):
        return [to_python_native(v) for v in obj]
    # pandas / numpy scalar
    try:
        if hasattr(obj, "item"):
            return obj.item()
    except Exception:
        pass
    return obj


# -------------------- routes --------------------
@app.route("/")
def index():
    hier = os.path.join(BASE_DIR, "AWC_Hierarchy_2025_09.parquet")
    if not os.path.exists(hier):
        hier = os.path.join(BASE_DIR, "AWC_Hierarchy_2025_09.csv")
    df_h = load_file_safe(hier)
    states = sorted(df_h["state_name"].dropna().unique()) if not df_h.empty else []
    return render_template("report.html", states=states)


@app.route("/hierarchy", methods=["POST"])
def hierarchy_api():
    f = request.json or {}
    month = f.get("month") or "2025-09"
    report = f.get("report") or "beneficiary"
    _, hier_path = resolve_paths_for(month, report)
    df = load_file_safe(hier_path)
    if df.empty:
        return jsonify({"districts": [], "projects": [], "sectors": []})
    state, dist, proj = f.get("state"), f.get("district"), f.get("project")
    districts = sorted(df.loc[df["state_name"] == state, "district_name"].dropna().unique()) if state else []
    projects = sorted(df.loc[(df["state_name"] == state) & (df["district_name"] == dist), "project_name"].dropna().unique()) if dist else []
    sectors = sorted(df.loc[(df["state_name"] == state) & (df["district_name"] == dist) & (df["project_name"] == proj), "sector_name"].dropna().unique()) if proj else []
    return jsonify({"districts": districts, "projects": projects, "sectors": sectors})


@app.route("/filter", methods=["POST"])
def filter_api():
    f = request.json or {}
    month = f.get("month") or "2025-09"
    report = f.get("report") or "beneficiary"
    data_path, hier_path = resolve_paths_for(month, report)
    df_data = load_file_safe(data_path)
    df_hierarchy = load_file_safe(hier_path)
    if df_data.empty:
        return jsonify({"records": [], "columns": [], "summary": {}, "totals": {}, "districts": [], "projects": [], "sectors": []})

    for col in ["state_name", "district_name", "project_name", "sector_name", "awc_name", "awc_code", "awc_id"]:
        if col not in df_data.columns:
            df_data[col] = ""

    hier_cols = ["state_name", "district_name", "project_name", "sector_name", "awc_name", "awc_code", "awc_id"]
    count_cols = [c for c in df_data.columns if c not in hier_cols and not c.endswith(("_id", "_code"))]

    for c in count_cols:
        df_data[c] = pd.to_numeric(df_data[c], errors="coerce").fillna(0).astype(int)

    dff = filter_common(df_data, f)

    # grouping level = same logic as before
    if f.get("sector"):
        grp, lbl = "awc_id", "AWC Name"
    elif f.get("project"):
        grp, lbl = "sector_name", "Sector Name"
    elif f.get("district"):
        grp, lbl = "project_name", "Project Name"
    elif f.get("state"):
        grp, lbl = "district_name", "District Name"
    else:
        grp, lbl = "state_name", "State Name"

    d = dff.groupby(grp)[count_cols].sum().reset_index().rename(columns={grp: lbl})

    first_col = lbl
    totals = {c: int(d[c].sum()) for c in count_cols}
    totals[first_col] = "Total"
    summary = {c: totals[c] for c in count_cols}

    state, dist, proj = f.get("state"), f.get("district"), f.get("project")
    districts = sorted(df_hierarchy.loc[df_hierarchy["state_name"] == state, "district_name"].dropna().unique()) if state and not df_hierarchy.empty else []
    projects = sorted(df_hierarchy.loc[(df_hierarchy["state_name"] == state) & (df_hierarchy["district_name"] == dist), "project_name"].dropna().unique()) if dist and not df_hierarchy.empty else []
    sectors = sorted(df_hierarchy.loc[(df_hierarchy["state_name"] == state) & (df_hierarchy["district_name"] == dist) & (df_hierarchy["project_name"] == proj), "sector_name"].dropna().unique()) if proj and not df_hierarchy.empty else []

    resp = {
        "records": d.to_dict(orient="records"),
        "columns": list(d.columns),
        "summary": summary,
        "totals": totals,
        "districts": districts,
        "projects": projects,
        "sectors": sectors
    }
    return jsonify(to_python_native(resp))


# -------------------- Combined report (Option C grouping) --------------------
@app.route("/combined-report", methods=["POST"])
def combined_report():
    """
    Payload:
    {
      "month": "2025-09",
      "state": "...", "district": "...", "project":"...", "sector":"...",
      "beneficiary_cols": ["total_pregnant_woman", ...],
      "staff_cols": ["aww_count", ...]
    }
    Groups at the same level as /filter and returns merged counts.
    """
    req = request.json or {}
    month = req.get("month") or "2025-09"
    filters = {k: req.get(k) for k in ("state", "district", "project", "sector")}
    filters = {k: v for k, v in filters.items() if v}

    ben_cols = req.get("beneficiary_cols", []) or []
    staff_cols = req.get("staff_cols", []) or []

    # Safety: if nothing selected, return empty
    if not ben_cols and not staff_cols:
        return jsonify({"records": [], "columns": [], "summary": {}, "totals": {}})

    # Load data
    ben_path, _ = resolve_paths_for(month, "beneficiary")
    staff_path, _ = resolve_paths_for(month, "staff")
    df_b = load_file_safe(ben_path)
    df_s = load_file_safe(staff_path)

    # ensure hierarchy columns exist
    for df in (df_b, df_s):
        for col in ["state_name", "district_name", "project_name", "sector_name", "awc_name", "awc_id"]:
            if col not in df.columns:
                df[col] = ""

    # Apply filters
    df_b = filter_common(df_b, filters)
    df_s = filter_common(df_s, filters)

    # Decide grouping level (same logic as /filter)
    if filters.get("sector"):
        grp, lbl = "awc_id", "AWC Name"
    elif filters.get("project"):
        grp, lbl = "sector_name", "Sector Name"
    elif filters.get("district"):
        grp, lbl = "project_name", "Project Name"
    elif filters.get("state"):
        grp, lbl = "district_name", "District Name"
    else:
        grp, lbl = "state_name", "State Name"

    # Prepare beneficiary aggregation (if any)
    df_b_agg = None
    if ben_cols:
        available_ben = [c for c in ben_cols if c in df_b.columns]
        if available_ben:
            for c in available_ben:
                df_b[c] = pd.to_numeric(df_b[c], errors="coerce").fillna(0).astype(int)
            df_b_agg = df_b.groupby(grp)[available_ben].sum().reset_index().rename(columns={grp: lbl})

    # Prepare staff aggregation (if any)
    df_s_agg = None
    if staff_cols:
        available_staff = [c for c in staff_cols if c in df_s.columns]
        if available_staff:
            for c in available_staff:
                df_s[c] = pd.to_numeric(df_s[c], errors="coerce").fillna(0).astype(int)
            df_s_agg = df_s.groupby(grp)[available_staff].sum().reset_index().rename(columns={grp: lbl})

    # Merge aggregated frames (outer join)
    if df_b_agg is not None and df_s_agg is not None:
        df_merged = pd.merge(df_b_agg, df_s_agg, on=lbl, how="outer")
    elif df_b_agg is not None:
        df_merged = df_b_agg
    elif df_s_agg is not None:
        df_merged = df_s_agg
    else:
        # none had available columns (maybe user selected names that don't exist)
        return jsonify({"records": [], "columns": [], "summary": {}, "totals": {}})

    # Fill NaN and convert to int for numeric columns
    numeric_cols = [c for c in df_merged.columns if c != lbl]
    for c in numeric_cols:
        df_merged[c] = pd.to_numeric(df_merged[c], errors="coerce").fillna(0).astype(int)

    # Build totals (footer) and summary (cards) — summary excludes label column
    totals = {c: int(df_merged[c].sum()) for c in numeric_cols}
    totals[lbl] = "Total"
    summary = {c: totals[c] for c in numeric_cols}

    resp = {
        "records": df_merged.to_dict(orient="records"),
        "columns": [lbl] + numeric_cols,
        "summary": summary,
        "totals": totals
    }
    return jsonify(to_python_native(resp))


@app.route("/download")
def download():
    params = {k: request.args.get(k) for k in ["month", "report", "state", "district", "project", "sector"]}
    month = params.get("month") or "2025-09"
    report = params.get("report") or "beneficiary"
    data_path, _ = resolve_paths_for(month, report)
    df_data = load_file_safe(data_path)
    if df_data.empty:
        buf = io.StringIO()
        pd.DataFrame().to_csv(buf, index=False)
        buf.seek(0)
        filename = f"{report}_Report_{month.replace('-', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        return send_file(io.BytesIO(buf.getvalue().encode()), mimetype="text/csv", as_attachment=True, download_name=filename)

    dff = filter_common(df_data, params)
    buf = io.StringIO()
    dff.to_csv(buf, index=False)
    buf.seek(0)
    prefix = "Beneficiary_Report" if report == "beneficiary" else "Staff_Report"
    filename = f"{prefix}_{month.replace('-', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return send_file(io.BytesIO(buf.getvalue().encode()), mimetype="text/csv", as_attachment=True, download_name=filename)


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5001)
