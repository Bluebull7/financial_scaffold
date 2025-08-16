#!/usr/bin/env bash
#
# run_pipeline.sh
#
# High‑level orchestrator for the QuickBooks → Alteryx → SQL Server →
# Power BI pipeline.  This script glues together the individual tasks
# implemented in the `scripts/` directory.  It accepts a single
# argument indicating which report type to process (income or expense)
# and invokes the extraction, transformation, loading and refresh steps
# in order.
#
# Before running this script you must set environment variables for
# database and Power BI credentials.  See below for details.
#
# Usage:
#   ./run_pipeline.sh income
#   ./run_pipeline.sh expense
#
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 <income|expense>" >&2
  exit 1
fi

REPORT_TYPE="$1"
case ${REPORT_TYPE} in
  income|expense)
    ;;
  *)
    echo "Invalid report type: ${REPORT_TYPE}.  Must be 'income' or 'expense'." >&2
    exit 1
    ;;
esac

# Determine script directory to locate executables relative to this file
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# Output directories
EXTRACT_DIR="${SCRIPT_DIR}/output/extract"
TRANSFORM_DIR="${SCRIPT_DIR}/output/transform"
mkdir -p "${EXTRACT_DIR}" "${TRANSFORM_DIR}"

echo "===== 1. Extracting QuickBooks data ====="
python3 "${SCRIPT_DIR}/scripts/quickbooks_extract.py" \
  --config "${SCRIPT_DIR}/config/config.json" \
  --properties "${SCRIPT_DIR}/config/properties.json" \
  --output-dir "${EXTRACT_DIR}"

echo "===== 2. Transforming data in Alteryx ====="
# Path to your Alteryx workflow or analytic app.  Replace with your own.
WORKFLOW_PATH="${SCRIPT_DIR}/alteryx/transform.yxmd"
# If you built an analytic app (.yxwz) with a control parameter for report type
# you can pass it via -r ${REPORT_TYPE}.

"${SCRIPT_DIR}/scripts/run_alteryx.sh" -w "${WORKFLOW_PATH}" -r "${REPORT_TYPE}"

echo "===== 3. Loading data into SQL Server ====="
# Find the transformed CSV.  In your workflow configure the output tool to
# write the cleaned data to TRANSFORM_DIR with a filename that includes the
# report type, e.g. income.csv or expense.csv.  Here we locate the first
# matching file.
CSV_FILE="$(find "${TRANSFORM_DIR}" -type f -name "${REPORT_TYPE}*.csv" | head -n1)"
if [[ -z "${CSV_FILE}" ]]; then
  echo "Error: no transformed CSV found for ${REPORT_TYPE} in ${TRANSFORM_DIR}" >&2
  exit 1
fi

# Choose target table based on report type
if [[ "${REPORT_TYPE}" == "income" ]]; then
  TABLE_NAME="dbo.Income"
else
  TABLE_NAME="dbo.Expense"
fi

python3 "${SCRIPT_DIR}/scripts/load_to_sql.py" \
  --csv "${CSV_FILE}" \
  --table "${TABLE_NAME}"

echo "===== 4. Refreshing Power BI dataset ====="
python3 "${SCRIPT_DIR}/scripts/refresh_powerbi.py" --wait

echo "Pipeline completed successfully for ${REPORT_TYPE} report"