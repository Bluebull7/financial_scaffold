# Financial ETL Pipeline Scaffold

This folder contains a lightweight scaffolding for a modular, end‑to‑end ETL pipeline
that ingests data from **QuickBooks**, transforms it in **Alteryx**, persists it
to **SQL Server**, and refreshes dashboards in **Power BI**.  The emphasis is on
automation and flexibility – all tasks are driven by Bash and Python scripts so
you can plug them into a scheduler, CI/CD pipeline or your favourite
orchestration tool.  Nothing here is specific to a single environment; where
possible, parameters are externalised via environment variables or command line
flags.

## Directory layout

```text
financial_scaffold/
├── README.md                # This file
├── run_pipeline.sh          # High‑level orchestrator
└── scripts/
    ├── quickbooks_extract.py  # Extract data from QuickBooks via Singer tap
    ├── run_alteryx.sh         # Kick off an Alteryx workflow or analytic app
    ├── load_to_sql.py         # Load transformed CSVs into SQL Server
    └── refresh_powerbi.py     # Trigger a Power BI dataset refresh
```

## Prerequisites

* **Python 3.8+** with the following packages installed:
  - `pandas`
  - `pyodbc`
  - `msal` (for Power BI authentication)
  - `requests`

  You can install these with `pip install -r requirements.txt` (create one
  yourself or install the packages directly).

* **Singer tap for QuickBooks** (`tap-quickbooks`) and Singer’s `target-csv`.
  These are community‑maintained CLI tools that stream QuickBooks data to CSV.
  Follow the instructions in the [Singer QuickBooks guide][singer-guide] to
  generate your `config.json` and `properties.json` files.  The guide describes
  how to set your OAuth client ID/secret, refresh token, start date and other
  options【316565771960933†L352-L363】.  You’ll need these files to run the
  extractor script.

* **Alteryx Designer** installed on a machine capable of running workflows via
  the command line.  The script `run_alteryx.sh` assumes the presence of
  `AlteryxEngineCmd.exe` and uses it to run workflows or analytic apps
  programmatically【461385788337462†L1150-L1163】.  You will need an Engine API
  licence for this feature.

* A **SQL Server** instance with network connectivity.  The loader script uses
  the `pyodbc` package to insert data into a table.  Provide server
  connection details via command line flags or environment variables.

* A **Power BI** workspace and dataset registered with an Azure AD service
  principal.  The `refresh_powerbi.py` script authenticates using the MSAL
  library and calls the Power BI REST API to trigger dataset refreshes.  You
  must register an Azure AD App and grant it the `Dataset.ReadWrite.All`
  permission, then collect the client ID, secret, tenant ID, workspace ID and
  dataset ID as described in the Power BI automation guide【102187761717978†L116-L132】.

[singer-guide]: https://www.dancingnumbers.com/python-quickbooks-integration/

## Pipeline overview

At a high level the ETL process works like this:

1. **Extract QuickBooks data** – `quickbooks_extract.py` wraps the
   `tap-quickbooks` CLI.  It reads your `config.json` and `properties.json`
   files and writes one or more CSVs to the specified output directory.  Singer
   makes it easy to select specific QuickBooks streams (e.g. Invoices,
   Expenses) and fields; the configuration example in the [guide][singer-guide]
   shows the required fields for a basic set‑up【316565771960933†L352-L363】.

2. **Transform data in Alteryx** – the raw CSVs are ingested into an Alteryx
   workflow.  Use Alteryx to clean, join and enrich the data.  To support
   dynamic report types (Income vs. Expense) create a **Batch Macro** with a
   *Control Parameter* that toggles the logic inside the macro.  The control
   parameter can enable or disable tool containers, filter different rows or
   choose between calculations.  Save the workflow or analytic app with the
   macro embedded.

3. **Run Alteryx from the command line** – `run_alteryx.sh` calls
   `AlteryxEngineCmd.exe` to execute your workflow.  This is the same method
   documented in the official Alteryx help; a workflow or analytic app can be
   run headless by passing it to `AlteryxEngineCmd.exe`【461385788337462†L1150-L1163】.
   For analytic apps, you can supply an `AppValues.xml` file to provide
   answers to interface questions (like the report type selector).  The
   script demonstrates how to generate a simple XML on the fly.

4. **Load into SQL Server** – `load_to_sql.py` reads the cleaned CSVs
   produced by your Alteryx workflow and inserts them into a SQL Server table
   via `pyodbc`.  The script accepts command line flags for server, database
   name, table name and credentials.  Use this script to perform a full
   refresh or incremental load depending on your needs.  If you require more
   throughput, consider using bulk insertion or SQL Server’s native `BULK
   INSERT` command.

5. **Refresh Power BI** – once the data has landed in SQL Server, call
   `refresh_powerbi.py` to trigger a dataset refresh via the Power BI REST
   API.  The script authenticates with Azure AD and sends a POST request to
   refresh your dataset.  It also optionally polls the refresh history to wait
   for completion and to report any errors.  The required parameters (client
   ID, secret, tenant ID, workspace ID and dataset ID) correspond to those
   described in the automation guide【102187761717978†L116-L132】.

## Running the pipeline

The wrapper script `run_pipeline.sh` ties everything together.  It accepts a
single argument, `income` or `expense`, which determines which report type is
processed.  The script performs the following steps:

1. Exports QuickBooks data via `quickbooks_extract.py`.
2. Calls `run_alteryx.sh` to execute the appropriate workflow and pass the
   report type as a control parameter.
3. Loads the resulting CSV into the corresponding SQL Server table via
   `load_to_sql.py`.
4. Triggers a Power BI dataset refresh via `refresh_powerbi.py`.

Before running the pipeline you must set up the environment variables for
database credentials and Power BI authentication.  See the comments in
`run_pipeline.sh` for details.

## Extensibility

Because each component is driven by command line parameters you can replace
individual pieces without affecting the rest.  For example, if you prefer to
extract data via QuickBooks’ REST API directly, you can swap out
`quickbooks_extract.py` with your own Python script.  Similarly, if you
implement complex transformations in a different tool (e.g. DBT or Pandas) you
can omit the Alteryx step entirely.  The same goes for the destination: the
loader script could easily be adapted to write to PostgreSQL, Snowflake or
another database by swapping out the connection string.

Feel free to modify these scripts to suit your infrastructure.  If you are
familiar with Docker and Terraform (as indicated), you might consider building
a container image that bundles the Python dependencies and Singer tap, and use
Terraform to provision the SQL Server instance and any necessary AWS
infrastructure.
