#!/usr/bin/env bash
#
# run_alteryx.sh
#
# This Bash script runs an Alteryx workflow or analytic app from the
# command line.  It wraps `AlteryxEngineCmd.exe` and provides a way to
# inject parameters into an analytic app via a temporary `AppValues.xml` file.
# Running workflows via the engine command line requires an Engine API
# licence【461385788337462†L1150-L1163】.
#
# Usage:
#   ./run_alteryx.sh -w /path/to/workflow.yxmd \
#                    -r income|expense \
#                    [-b "/c/Program Files/Alteryx/bin"]
#
# Options:
#   -w  Path to the workflow (.yxmd) or analytic app (.yxwz) file
#   -r  Report type (income or expense).  Passed into the app as a control parameter
#   -b  Optional path to the Alteryx bin folder.  Defaults to $ALTERYX_BIN_PATH or
#       "C:/Program Files/Alteryx/bin" on Windows.  On Linux/macOS this script
#       assumes a wine layer or remote execution.
#   -a  Optional additional parameters to pass directly to AlteryxEngineCmd.exe
#
# The report type flag is used to build a simple XML that answers a
# control parameter called REPORT_TYPE in an analytic app.  If you’re
# running a standard workflow (.yxmd) that doesn’t expose questions, the
# parameter is ignored.

set -euo pipefail

usage() {
  sed -n '3,30p' "$0"
  exit 1
}

WORKFLOW=""
REPORT_TYPE=""
BIN_PATH="${ALTERYX_BIN_PATH:-}"  # allow overriding via environment
EXTRA_OPTS=""

while getopts ":w:r:b:a:" opt; do
  case ${opt} in
    w)
      WORKFLOW=${OPTARG}
      ;;
    r)
      REPORT_TYPE=${OPTARG}
      ;;
    b)
      BIN_PATH=${OPTARG}
      ;;
    a)
      EXTRA_OPTS=${OPTARG}
      ;;
    *)
      usage
      ;;
  esac
done

if [[ -z "${WORKFLOW}" ]]; then
  echo "Error: workflow path is required" >&2
  usage
fi

# Determine default bin path if not provided
if [[ -z "${BIN_PATH}" ]]; then
  if [[ "$(uname -s)" == "Linux" ]]; then
    # Example fallback for Linux when running under Wine or container
    BIN_PATH="/opt/alteryx/bin"
  else
    BIN_PATH="C:/Program Files/Alteryx/bin"
  fi
fi

ENGINE_CMD="${BIN_PATH}/AlteryxEngineCmd.exe"

if [[ ! -f "${ENGINE_CMD}" ]]; then
  echo "Error: AlteryxEngineCmd.exe not found at ${ENGINE_CMD}" >&2
  exit 1
fi

# Build app values XML if a report type was provided
APP_XML=""
if [[ -n "${REPORT_TYPE}" ]]; then
  # Validate value
  case ${REPORT_TYPE} in
    income|expense)
      ;;
    *)
      echo "Error: report type must be 'income' or 'expense'" >&2
      exit 1
      ;;
  esac
  APP_XML=$(mktemp --suffix=.xml)
  cat >"${APP_XML}" <<EOF
<WizardValues ShowDebugMessages="False">
  <Value name="REPORT_TYPE">${REPORT_TYPE}</Value>
</WizardValues>
EOF
fi

# Assemble the command to run.  For analytic apps (.yxwz) the XML must
# appear after the app path.  For plain workflows (.yxmd) we omit the
# XML entirely.  Additional options can be passed via EXTRA_OPTS.

EXT="${WORKFLOW##*.}"
if [[ "${EXT}" == "yxwz" && -n "${APP_XML}" ]]; then
  CMD=("${ENGINE_CMD}" "${WORKFLOW}" "${APP_XML}" ${EXTRA_OPTS})
else
  CMD=("${ENGINE_CMD}" "${WORKFLOW}" ${EXTRA_OPTS})
fi

echo "Running Alteryx workflow: ${WORKFLOW}" >&2
"${CMD[@]}"
EXIT_CODE=$?

if [[ -n "${APP_XML}" ]]; then
  rm -f "${APP_XML}"
fi

exit ${EXIT_CODE}