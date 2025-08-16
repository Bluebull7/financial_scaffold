"""
QuickBooks Online API Wrapper
-----------------------------

This module provides a simple Python wrapper around the QuickBooks Online
Accounting API. It handles OAuth2 token refresh, GET/POST requests, and
exposes helper methods for common operations such as fetching the list of
classes, retrieving transactions via the query API, updating transactions
with class assignments, and running the Sales by Class report.

The QuickBooks Online API uses minor versions to version its schema. As of
August 1 2025, minor versions 1–74 are deprecated and all API calls default
to minor version 75【202677962121860†L14-L16】. This wrapper therefore sends
`minorversion=75` by default on every request. You can override the minor
version by passing a different value to any of the public methods.

Authentication
^^^^^^^^^^^^^^

Authentication is performed via OAuth 2.0. You must supply your app's
`client_id`, `client_secret`, and a long‑lived `refresh_token` when
constructing the ``QuickBooksAPI`` object. The wrapper uses these values to
obtain a short‑lived `access_token` from Intuit's token endpoint. See the
Intuit Developer documentation for details on obtaining OAuth credentials
and refresh tokens. This module does not persist tokens; a new access
token is requested whenever the previous token expires or when the ``refresh``
method is explicitly invoked.

Example usage::

    from qbo_api import QuickBooksAPI
    import os

    qbo = QuickBooksAPI(
        client_id=os.environ['QBO_CLIENT_ID'],
        client_secret=os.environ['QBO_CLIENT_SECRET'],
        refresh_token=os.environ['QBO_REFRESH_TOKEN'],
        realm_id=os.environ['QBO_REALM_ID'],
    )

    # Refresh the OAuth token before making API calls
    qbo.refresh_access_token()

    # Fetch available classes
    classes = qbo.get_classes()

    # Query invoices updated since a given date
    invoices = qbo.query_entities(
        entity_type="Invoice",
        where="Metadata.LastUpdatedTime > '2025-07-01'",
    )

    # Update a single invoice to set the transaction‑level class
    invoice = invoices[0]
    invoice['ClassRef'] = {'value': '5000000000000013172', 'name': 'Maintenance'}
    result = qbo.update_entity('invoice', invoice['Id'], invoice)

Note: This wrapper intentionally keeps API responses in raw JSON form to
avoid losing any fields added in future minor versions. Callers should
handle unknown fields gracefully【202677962121860†L85-L86】.

"""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)


class QuickBooksAPIError(Exception):
    """Custom exception type for QuickBooks API errors."""


@dataclass
class QuickBooksAPI:
    """A simple wrapper around the QuickBooks Online Accounting API.

    Attributes
    ----------
    client_id : str
        The OAuth client ID of your QuickBooks app.
    client_secret : str
        The OAuth client secret of your QuickBooks app.
    refresh_token : str
        A long‑lived refresh token obtained during OAuth authorization.
    realm_id : str
        The ID of the QuickBooks company (sometimes called the realm ID).
    access_token : Optional[str]
        The current bearer token used for authorization. Populated after
        calling :meth:`refresh_access_token`.
    """

    client_id: str
    client_secret: str
    refresh_token: str
    realm_id: str
    access_token: Optional[str] = None

    # Endpoint constants
    TOKEN_URL: str = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
    API_BASE_URL: str = "https://quickbooks.api.intuit.com/v3/company"

    def refresh_access_token(self) -> None:
        """Refresh the OAuth access token using the stored refresh token.

        Raises
        ------
        QuickBooksAPIError
            If the token refresh fails.
        """
        logger.info("Refreshing QuickBooks access token")
        auth_header = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        headers = {
            "Authorization": f"Basic {auth_header}",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
        }
        response = requests.post(self.TOKEN_URL, headers=headers, data=data)
        if not response.ok:
            logger.error("Failed to refresh access token: %s", response.text)
            raise QuickBooksAPIError(
                f"Token refresh failed with status {response.status_code}: {response.text}"
            )
        payload = response.json()
        self.access_token = payload.get("access_token")
        self.refresh_token = payload.get("refresh_token", self.refresh_token)
        logger.debug("Obtained new access token ending with ...%s", self.access_token[-5:] if self.access_token else None)

    def _ensure_token(self) -> None:
        """Ensure that there is a valid access token.

        If no access token has been fetched yet, this method will attempt to
        refresh it. If the access token is missing after refresh, an error is
        raised.
        """
        if not self.access_token:
            self.refresh_access_token()
        if not self.access_token:
            raise QuickBooksAPIError("Unable to obtain access token")

    def _request(self, method: str, url: str, *, params: Optional[Dict[str, Any]] = None,
                 json_body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Internal helper to send an HTTP request with authorization.

        Parameters
        ----------
        method : str
            HTTP method (GET, POST, etc.)
        url : str
            Full URL for the API endpoint.
        params : dict, optional
            Query parameters to include in the request.
        json_body : dict, optional
            JSON body to send with the request (for POST/PUT operations).

        Returns
        -------
        dict
            Parsed JSON response.

        Raises
        ------
        QuickBooksAPIError
            If the HTTP response indicates an error.
        """
        self._ensure_token()
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        logger.debug("Sending %s request to %s with params=%s", method, url, params)
        response = requests.request(method, url, headers=headers, params=params, json=json_body)
        if response.status_code == 401:
            # Token might be expired. Refresh and retry once.
            logger.info("Access token expired, refreshing and retrying request")
            self.refresh_access_token()
            headers["Authorization"] = f"Bearer {self.access_token}"
            response = requests.request(method, url, headers=headers, params=params, json=json_body)
        if not response.ok:
            logger.error("QuickBooks API error %s: %s", response.status_code, response.text)
            raise QuickBooksAPIError(
                f"API request failed with status {response.status_code}: {response.text}"
            )
        try:
            return response.json()
        except json.JSONDecodeError as ex:
            logger.error("Failed to decode JSON response: %s", ex)
            raise QuickBooksAPIError("Invalid JSON response from QuickBooks API") from ex

    # Public methods
    def get_classes(self, *, minor_version: str = "75") -> List[Dict[str, Any]]:
        """Retrieve all class entities for the company.

        Returns a list of class records. Each record includes `Id`, `Name`,
        `FullQualifiedName`, and other metadata. Classes are returned in the
        order provided by the API.
        """
        query = "select * from Class"
        url = f"{self.API_BASE_URL}/{self.realm_id}/query"
        params = {
            "query": query,
            "minorversion": minor_version,
        }
        result = self._request("GET", url, params=params)
        # The response structure has `QueryResponse` containing `Class` list
        classes = result.get("QueryResponse", {}).get("Class", [])
        logger.info("Fetched %d classes", len(classes))
        return classes

    def query_entities(self, entity_type: str, where: Optional[str] = None, *, minor_version: str = "75",
                       limit: int = 1000) -> List[Dict[str, Any]]:
        """Run a select query against any supported entity type.

        Parameters
        ----------
        entity_type : str
            Name of the entity to query (e.g. ``Invoice``, ``Bill``, ``Purchase``).
        where : str, optional
            Optional where clause (without the 'where' keyword) to filter results.
        minor_version : str
            Minor version to use for the API call. Defaults to ``'75'``.
        limit : int
            Maximum number of records to return. QuickBooks limits results to
            1000 rows per query.

        Returns
        -------
        list of dict
            The list of entity records returned by the query.
        """
        base_query = f"select * from {entity_type}"
        if where:
            base_query += f" where {where}"
        base_query += f" maxresults {limit}"
        url = f"{self.API_BASE_URL}/{self.realm_id}/query"
        params = {
            "query": base_query,
            "minorversion": minor_version,
        }
        result = self._request("GET", url, params=params)
        records = result.get("QueryResponse", {}).get(entity_type, [])
        logger.info("Fetched %d %s records", len(records), entity_type)
        return records

    def update_entity(self, entity_type: str, entity_id: str, entity: Dict[str, Any], *, minor_version: str = "75") -> Dict[str, Any]:
        """Update a single entity via POST.

        QuickBooks uses a POST to the entity endpoint for both create and update
        operations. To update an existing entity, you must include its ``Id``
        and ``SyncToken`` fields, along with any fields you wish to change.

        Parameters
        ----------
        entity_type : str
            The lower‑case name of the entity (e.g. ``invoice``, ``bill``).
        entity_id : str
            The ID of the entity to update.
        entity : dict
            A dictionary representing the entity payload. Must include ``Id`` and
            ``SyncToken``.
        minor_version : str
            Minor version to use for the API call.

        Returns
        -------
        dict
            The updated entity returned by the API.
        """
        url = f"{self.API_BASE_URL}/{self.realm_id}/{entity_type}/{entity_id}"
        params = {
            "minorversion": minor_version,
        }
        result = self._request("POST", url, params=params, json_body=entity)
        logger.debug("Updated %s %s", entity_type, entity_id)
        return result.get(entity_type.capitalize(), result)

    def create_entity(self, entity_type: str, entity: Dict[str, Any], *, minor_version: str = "75") -> Dict[str, Any]:
        """Create a new entity via POST.

        Parameters
        ----------
        entity_type : str
            Lower‑case entity name (e.g. ``class``, ``invoice``).
        entity : dict
            The entity payload. Should not include ``Id`` or ``SyncToken`` for
            new entities.

        Returns
        -------
        dict
            The created entity as returned by the API.
        """
        url = f"{self.API_BASE_URL}/{self.realm_id}/{entity_type}"
        params = {
            "minorversion": minor_version,
        }
        result = self._request("POST", url, params=params, json_body=entity)
        return result.get(entity_type.capitalize(), result)

    def run_report(self, report_name: str, *, minor_version: str = "75", **report_params: Any) -> Dict[str, Any]:
        """Run an accounting report, such as 'SalesByClass'.

        Parameters
        ----------
        report_name : str
            Name of the report (e.g. ``SalesByClass``).
        report_params : dict
            Additional query string parameters supported by the report API, such
            as ``date_start``, ``date_end``, or ``summarize_column_by``.

        Returns
        -------
        dict
            The report response as a dictionary.
        """
        url = f"{self.API_BASE_URL}/{self.realm_id}/reports/{report_name}"
        params = {
            "minorversion": minor_version,
        }
        params.update(report_params)
        logger.debug("Running report %s with params %s", report_name, params)
        return self._request("GET", url, params=params)