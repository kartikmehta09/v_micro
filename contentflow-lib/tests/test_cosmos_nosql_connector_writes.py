"""Unit tests for the write operations of CosmosNoSQLConnector (create, replace, upsert)."""

import pytest
from unittest.mock import AsyncMock

from azure.core import MatchConditions

from contentflow.connectors.cosmos_nosql_connector import CosmosNoSQLConnector


def _make_connector(container_proxy) -> CosmosNoSQLConnector:
    """Return a connector whose container proxy is already initialised (no SDK client)."""
    connector = CosmosNoSQLConnector(
        name="test",
        settings={
            "endpoint": "https://fake-account.documents.azure.com:443/",
            "key": "fake-key==",
            "database": "testdb",
            "container": "testcontainer",
        },
    )
    connector._container_proxy = container_proxy
    return connector


async def test_ac19_connector_write_methods():
    """create_item, replace_item (unconditional) and upsert_item delegate to the container
    proxy and return plain dicts; no write-retry option is ever passed (AC-19, FR-009)."""
    proxy = AsyncMock()
    proxy.create_item.return_value = {"id": "a", "_etag": "e1"}
    proxy.replace_item.return_value = {"id": "a", "_etag": "e2"}
    proxy.upsert_item.return_value = {"id": "a", "_etag": "e3"}
    connector = _make_connector(proxy)

    created = await connector.create_item({"id": "a", "v": 1})
    replaced = await connector.replace_item("a", {"id": "a", "v": 2})
    upserted = await connector.upsert_item({"id": "a", "v": 3})

    assert created == {"id": "a", "_etag": "e1"} and type(created) is dict
    assert replaced == {"id": "a", "_etag": "e2"} and type(replaced) is dict
    assert upserted == {"id": "a", "_etag": "e3"} and type(upserted) is dict

    proxy.create_item.assert_awaited_once_with(body={"id": "a", "v": 1})
    # Without an etag the replace is unconditional: no etag and no match condition.
    proxy.replace_item.assert_awaited_once_with(item="a", body={"id": "a", "v": 2})
    proxy.upsert_item.assert_awaited_once_with(body={"id": "a", "v": 3})

    for method in (proxy.create_item, proxy.replace_item, proxy.upsert_item):
        assert "retry_write" not in method.await_args.kwargs


async def test_ac19_replace_with_etag_uses_if_not_modified():
    """replace_item with an etag asks the service to replace only when the item is unchanged."""
    proxy = AsyncMock()
    proxy.replace_item.return_value = {"id": "a"}
    connector = _make_connector(proxy)

    await connector.replace_item("a", {"id": "a", "v": 2}, etag='"etag-1"')

    proxy.replace_item.assert_awaited_once_with(
        item="a",
        body={"id": "a", "v": 2},
        etag='"etag-1"',
        match_condition=MatchConditions.IfNotModified,
    )
    assert "retry_write" not in proxy.replace_item.await_args.kwargs


async def test_ac19_write_errors_propagate_unchanged():
    """SDK errors are not swallowed or translated by the connector."""
    from azure.cosmos import exceptions as cosmos_exceptions

    proxy = AsyncMock()
    proxy.create_item.side_effect = cosmos_exceptions.CosmosResourceExistsError(
        status_code=409, message="exists"
    )
    connector = _make_connector(proxy)

    with pytest.raises(cosmos_exceptions.CosmosResourceExistsError):
        await connector.create_item({"id": "a"})
