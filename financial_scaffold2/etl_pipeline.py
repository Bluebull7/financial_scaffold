"""
Categorization ETL Pipeline
---------------------------

This module implements a modular extraction/transformation/load (ETL) pipeline
for categorizing income and expense transactions using QuickBooks Online's
class tracking feature. The pipeline reads a JSON configuration (edited via
``config_editor.py``), fetches transactions from the QuickBooks API, applies
class mappings based on vendor names or descriptions, updates transactions
via the API, and optionally persists processed data to a SQL Server database.

Major Functions
^^^^^^^^^^^^^^^

* ``load_config`` – Load a JSON configuration file.
* ``match_class`` – Determine the appropriate class for a transaction
  given the config's pattern mappings.
* ``apply_classification`` – Apply class IDs/names to a transaction object
  according to the selected tracking mode (transaction‑level or line‑level).
* ``sync`` – Orchestrate extraction of entities, classification, updates,
  optional database persistence, and reporting.

The pipeline is designed to be controlled from the command line. Use
``python etl_pipeline.py --help`` for details on available subcommands.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import argparse

from qbo_api import QuickBooksAPI, QuickBooksAPIError

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


# -----------------------------------------------------------------------------
# Configuration handling
# -----------------------------------------------------------------------------


def load_config(config_path: str | Path) -> Dict[str, Any]:
    path = Path(config_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Config file {path} does not exist")
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if "tracking_mode" not in data:
        data["tracking_mode"] = "transaction"
    if "mappings" not in data:
        data["mappings"] = []
    if "default_class" not in data:
        data["default_class"] = {"id": "", "name": ""}
    return data


# -----------------------------------------------------------------------------
# Classification logic
# -----------------------------------------------------------------------------


def match_class_for_text(text: str, mappings: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Return the first class mapping whose pattern appears in the given text.

    The matching is case‑insensitive. If no pattern matches, returns None.

    Parameters
    ----------
    text : str
        Vendor name or description to search.
    mappings : list of dict
        Each mapping must contain 'pattern', 'class_id' and 'class_name'.
    """
    text_lower = text.lower() if text else ""
    for m in mappings:
        pattern = m.get("pattern", "").lower()
        if pattern and pattern in text_lower:
            return m
    return None


def extract_vendor_and_description(txn: Dict[str, Any]) -> Tuple[str, str]:
    """Extract vendor name and description from a transaction dictionary.

    This helper supports common entity types like Invoice, Bill, Purchase and
    JournalEntry. It attempts to read ``VendorRef`` or ``EntityRef`` names
    and the transaction description or line memo.
    """
    vendor = ""
    description = ""
    # VendorRef may be present for Bills, Purchases, etc.
    vendor_ref = txn.get("VendorRef") or txn.get("CustomerRef") or txn.get("EntityRef")
    if isinstance(vendor_ref, dict):
        vendor = vendor_ref.get("name", "")
    # Description can be on the transaction or on the first line item
    description = txn.get("DocNumber", "")
    if not description:
        description = txn.get("PrivateNote", "")
    if not description:
        # Look at first line memo/description
        lines = txn.get("Line", [])
        if lines and isinstance(lines, list):
            first_line = lines[0]
            description = first_line.get("Description", "") or first_line.get("DetailType", "")
    return vendor, description


def apply_classification(txn: Dict[str, Any], mapping: Dict[str, str], mode: str) -> None:
    """Mutate a transaction dictionary in place to apply the specified class.

    Parameters
    ----------
    txn : dict
        The QuickBooks transaction object. Must include 'Id' and 'SyncToken'
        when updating existing entities.
    mapping : dict
        Contains 'class_id' and optionally 'class_name'.
    mode : str
        Either 'transaction' to set a single class for the whole transaction
        or 'line' to set classes on each detail line.
    """
    class_ref = {
        "value": mapping.get("class_id"),
        "name": mapping.get("class_name"),
    }
    if mode == "transaction":
        txn["ClassRef"] = class_ref
    elif mode == "line":
        lines = txn.get("Line", [])
        for line in lines:
            # Only apply to lines that support class assignment
            line_detail = None
            if "SalesItemLineDetail" in line:
                line_detail = line["SalesItemLineDetail"]
            elif "ItemBasedExpenseLineDetail" in line:
                line_detail = line["ItemBasedExpenseLineDetail"]
            elif "AccountBasedExpenseLineDetail" in line:
                line_detail = line["AccountBasedExpenseLineDetail"]
            if line_detail is not None:
                line_detail["ClassRef"] = class_ref
    else:
        raise ValueError(f"Unknown tracking mode: {mode}")


def classify_transaction(txn: Dict[str, Any], config: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Classify a transaction using the configuration.

    Returns the mapping used, or None if no pattern matched and no default.
    """
    vendor, description = extract_vendor_and_description(txn)
    mapping = match_class_for_text(vendor, config.get("mappings", [])) or \
        match_class_for_text(description, config.get("mappings", []))
    if mapping:
        return mapping
    # Fallback to default class if specified
    default_cls = config.get("default_class")
    if default_cls and default_cls.get("id"):
        return {
            "pattern": "*",  # indicates default
            "class_id": default_cls["id"],
            "class_name": default_cls.get("name", ""),
        }
    return None


# -----------------------------------------------------------------------------
# Synchronization logic
# -----------------------------------------------------------------------------


def sync_entities(api: QuickBooksAPI, config: Dict[str, Any], *, entity_type: str, since: str,
                  dry_run: bool = False, limit: int = 100) -> int:
    """Synchronize and categorize entities of a given type.

    This function queries the QuickBooks API for entities updated since the
    provided ISO date/time, applies class mappings, and updates each entity
    using the API unless ``dry_run`` is True. It returns the number of
    processed entities.

    Parameters
    ----------
    api : QuickBooksAPI
        Authenticated API wrapper instance.
    config : dict
        Configuration dictionary loaded from JSON.
    entity_type : str
        The QuickBooks entity type to process (e.g. 'Invoice', 'Bill').
    since : str
        ISO formatted date/time string. Only entities with ``Metadata.LastUpdatedTime``
        greater than this value are returned.
    dry_run : bool
        If True, do not post updates to QuickBooks. Use for testing.
    limit : int
        Maximum number of records to process in one run.

    Returns
    -------
    int
        Number of entities processed (and updated if not dry_run).
    """
    where_clause = f"Metadata.LastUpdatedTime > '{since}'"
    entities = api.query_entities(entity_type, where=where_clause, limit=limit)
    count = 0
    for entity in entities:
        mapping = classify_transaction(entity, config)
        if not mapping:
            logger.info("%s %s: no matching class", entity_type, entity.get("Id"))
            continue
        apply_classification(entity, mapping, config.get("tracking_mode", "transaction"))
        if dry_run:
            logger.info("Dry‑run: would update %s %s with class %s", entity_type, entity.get("Id"), mapping["class_name"])
        else:
            try:
                updated = api.update_entity(entity_type.lower(), entity.get("Id"), entity)
                logger.info("Updated %s %s with class %s", entity_type, entity.get("Id"), mapping["class_name"])
            except QuickBooksAPIError as e:
                logger.error("Failed to update %s %s: %s", entity_type, entity.get("Id"), e)
        count += 1
    return count


# -----------------------------------------------------------------------------
# Command‑line interface
# -----------------------------------------------------------------------------


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Categorize QuickBooks transactions via class tracking")
    parser.add_argument("command", choices=["sync", "report", "validate"], help="Operation to perform")
    parser.add_argument("--config", "-c", default="config.json", help="Path to JSON configuration file")
    parser.add_argument("--entity", "-e", default="Invoice", help="Entity type to process (Invoice, Bill, etc.)")
    parser.add_argument("--since", "-s", default=(datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")),
                        help="ISO datetime; fetch entities updated after this moment")
    parser.add_argument("--dry-run", action="store_true", help="Perform a dry run without updating entities")
    parser.add_argument("--limit", type=int, default=100, help="Maximum number of entities to fetch")
    parser.add_argument("--report-name", default="SalesByClass", help="Name of report to run when command=report")
    return parser.parse_args(argv)


def validate_config(config: Dict[str, Any]) -> bool:
    """Validate a configuration dictionary. Returns True if valid, else False.

    Checks include the presence of required keys and simple sanity checks on
    mapping entries.
    """
    if config.get("tracking_mode") not in {"transaction", "line"}:
        logger.error("tracking_mode must be 'transaction' or 'line'")
        return False
    for m in config.get("mappings", []):
        if not m.get("pattern") or not m.get("class_id"):
            logger.error("Each mapping must have 'pattern' and 'class_id': %s", m)
            return False
    return True


def main(argv: Optional[List[str]] = None) -> None:
    args = parse_args(argv)
    config = load_config(args.config)
    if not validate_config(config):
        logger.error("Configuration validation failed")
        sys.exit(1)

    # Load OAuth credentials from environment variables to avoid hardcoding
    client_id = os.getenv("QBO_CLIENT_ID")
    client_secret = os.getenv("QBO_CLIENT_SECRET")
    refresh_token = os.getenv("QBO_REFRESH_TOKEN")
    realm_id = os.getenv("QBO_REALM_ID")
    if not all([client_id, client_secret, refresh_token, realm_id]):
        logger.error("Missing one or more required environment variables: QBO_CLIENT_ID, "
                     "QBO_CLIENT_SECRET, QBO_REFRESH_TOKEN, QBO_REALM_ID")
        sys.exit(1)
    api = QuickBooksAPI(client_id=client_id, client_secret=client_secret,
                         refresh_token=refresh_token, realm_id=realm_id)
    try:
        api.refresh_access_token()
    except QuickBooksAPIError as e:
        logger.error("Authentication failed: %s", e)
        sys.exit(1)

    if args.command == "sync":
        processed = sync_entities(api, config, entity_type=args.entity, since=args.since,
                                 dry_run=args.dry_run, limit=args.limit)
        logger.info("Processed %d %s entities", processed, args.entity)
    elif args.command == "report":
        # Generate and print a summary report by class
        report = api.run_report(args.report_name)
        logger.info("Report fetched: %s", args.report_name)
        print(json.dumps(report, indent=2))
    elif args.command == "validate":
        # Already validated above; just print success message
        logger.info("Configuration is valid")


if __name__ == "__main__":
    main()