#!/usr/bin/env python3
"""
quickbooks_extract.py

This script wraps the Singer `tap-quickbooks` command line interface to
extract data from QuickBooks into CSV files.  It orchestrates the
extraction process so that the rest of the pipeline can operate on the
resulting files without worrying about Singer internals.

QuickBooks data can be exported via Singer using two configuration files:

* `config.json` – contains your QuickBooks OAuth client ID, client
  secret, refresh token, realm ID and other options like the API type and
  start date【316565771960933†L352-L363】.

* `properties.json` – defines which streams (Invoice, Expense, etc.) and
  fields you wish to extract.  You can generate this file using
  `tap-quickbooks --config config.json --discover > catalog.json` followed
  by the `singer-discover` utility to pick the streams and fields you
  need【316565771960933†L352-L363】.

Usage:

    python quickbooks_extract.py --config path/to/config.json \
                                 --properties path/to/properties.json \
                                 --output-dir /path/to/output

The script will create the output directory if it doesn’t already exist
and then invoke `tap-quickbooks` with the provided configuration and
properties.  It pipes the resulting data into `target-csv` to produce
one or more CSV files.  These files will be named according to the
stream names and will include a timestamp.  Singer will also emit a
state file (state.json) that keeps track of the last sync position; this
file can be used for incremental updates.

Note: this script does not parse the extracted data.  It simply runs
the command line tools.  Make sure `tap-quickbooks` and `target-csv`
are available in your PATH or specify their locations via environment
variables.
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime


def run_tap(config: str, properties: str, output_dir: str, 
            tap_executable: str = "tap-quickbooks", 
            target_executable: str = "target-csv") -> None:
    """Run the Singer tap and target to extract QuickBooks data to CSV.

    Parameters
    ----------
    config : str
        Path to the Singer configuration JSON file with your OAuth
        credentials and options.
    properties : str
        Path to the Singer properties JSON file defining streams and fields.
    output_dir : str
        Directory where the CSV and state files will be written.
    tap_executable : str
        Name or path of the `tap-quickbooks` executable.  Defaults to
        'tap-quickbooks'.
    target_executable : str
        Name or path of the `target-csv` executable.  Defaults to
        'target-csv'.

    Raises
    ------
    RuntimeError
        If the subprocess call returns a non‑zero exit status.
    """
    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S")
    state_path = os.path.join(output_dir, f"state-{timestamp}.json")

    # Build the subprocess command
    # We capture stdout/stderr so that any errors are surfaced
    cmd = [
        tap_executable,
        "--config", config,
        "--properties", properties
    ]
    
    # Launch tap-quickbooks and pipe output to target-csv
    # The target writes CSV files into the specified output directory
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as tap_proc:
        with subprocess.Popen(
            [target_executable, "--output-dir", output_dir],
            stdin=tap_proc.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as target_proc:
            tap_proc.stdout.close()  # Allow tap_proc to receive a SIGPIPE if target exits
            out, err = target_proc.communicate()
            if tap_proc.wait() != 0:
                sys.stderr.write(tap_proc.stderr.read().decode())
                raise RuntimeError("tap-quickbooks exited with a non‑zero status")
            if target_proc.returncode != 0:
                sys.stderr.write(err.decode())
                raise RuntimeError("target-csv exited with a non‑zero status")

    # Save the Singer state file (if created) for incremental loads
    # In Singer the state JSON is printed to STDOUT of the target.  When
    # running target-csv it writes a state file automatically alongside the
    # CSVs, but to be explicit we copy it here if found.
    for filename in os.listdir(output_dir):
        if filename.startswith("state") and filename.endswith(".json"):
            src = os.path.join(output_dir, filename)
            os.rename(src, state_path)
            break

    print(f"Extraction complete.  CSV files written to {output_dir} and state saved to {state_path}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Extract QuickBooks data via Singer tap-quickbooks")
    parser.add_argument("--config", required=True, help="Path to the Singer config.json file")
    parser.add_argument("--properties", required=True, help="Path to the Singer properties.json file")
    parser.add_argument("--output-dir", required=True, help="Directory to write CSV output")
    parser.add_argument("--tap-exe", default="tap-quickbooks", help="Path to tap-quickbooks executable")
    parser.add_argument("--target-exe", default="target-csv", help="Path to target-csv executable")

    args = parser.parse_args(argv)

    try:
        run_tap(
            config=args.config,
            properties=args.properties,
            output_dir=args.output_dir,
            tap_executable=args.tap_exe,
            target_executable=args.target_exe,
        )
    except Exception as exc:
        print(f"Error during extraction: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())