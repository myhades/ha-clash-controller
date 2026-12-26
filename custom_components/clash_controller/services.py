"""Services for the Clash Controller."""

import asyncio
import json
from urllib.parse import quote

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import (
    API_CALL_SERVICE_NAME,
    DNS_QUERY_SERVICE_NAME,
    DOMAIN,
    FILTER_CONNECTION_SERVICE_NAME,
    GET_LATENCY_SERVICE_NAME,
    GET_RULE_SERVICE_NAME,
    REBOOT_CORE_SERVICE_NAME,
    RELOAD_CONFIG_SERVICE_NAME,
    UNFIX_PROXY_SERVICE_NAME,
)
from .coordinator import ClashControllerCoordinator

HOST_KEYWORD = "host"
SRC_HOSTNAME_KEYWORD = "src_hostname"
DES_HOSTNAME_KEYWORD = "des_hostname"
CLOSE_CONNECTION = "close_connection"

GROUP_NAME = "group"
NODE_NAME = "node"
TEST_URL = "url"
TEST_TIMEOUT = "timeout"
KEEP_FIXED = "keep_fixed"

DOMAIN_NAME = "domain_name"
RECORD_TYPE = "record_type"

RULE_TYPE = "rule_type"
RULE_PAYLOAD = "rule_payload"
RULE_PROXY = "rule_proxy"

API_ENDPOINT = "api_endpoint"
API_METHOD = "api_method"
API_PARAMS = "api_params"
API_DATA = "api_data"
API_READ_LINE = "read_line"

DEVICE_ONLY_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
    }
)

FILTER_CONNECTION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
        vol.Optional(CLOSE_CONNECTION): cv.boolean,
        vol.Optional(HOST_KEYWORD): cv.string,
        vol.Optional(SRC_HOSTNAME_KEYWORD): cv.string,
        vol.Optional(DES_HOSTNAME_KEYWORD): cv.string,
    }
)

GET_LATENCY_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
        vol.Optional(GROUP_NAME): cv.string,
        vol.Optional(NODE_NAME): cv.string,
        vol.Optional(TEST_URL): cv.string,
        vol.Optional(TEST_TIMEOUT): cv.positive_int,
        vol.Optional(KEEP_FIXED): cv.boolean,
    }
)

UNFIX_PROXY_SCHEMA = DEVICE_ONLY_SCHEMA.extend(
    {vol.Required(GROUP_NAME): vol.All(cv.string, vol.Length(min=1))}
)

DNS_QUERY_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
        vol.Required(DOMAIN_NAME): cv.string,
        vol.Optional(RECORD_TYPE): cv.string,
    }
)

GET_RULE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
        vol.Optional(RULE_TYPE): cv.string,
        vol.Optional(RULE_PAYLOAD): cv.string,
        vol.Optional(RULE_PROXY): cv.string,
    }
)

API_CALL_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_ID): cv.string,
        vol.Required(API_ENDPOINT): cv.string,
        vol.Required(API_METHOD): cv.string,
        vol.Optional(API_PARAMS): cv.string,
        vol.Optional(API_DATA): cv.string,
        vol.Optional(API_READ_LINE): cv.positive_int,
    }
)

class ClashServicesSetup:
    """Class to handle Integration Services."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.setup_services()

    def setup_services(self) -> None:
        """Initialise the services."""

        def _register(
            service_name: str,
            handler,
            schema: vol.Schema,
            supports_response: SupportsResponse | None = None,
        ) -> None:
            if self.hass.services.has_service(DOMAIN, service_name):
                return
            kwargs = {"schema": schema}
            if supports_response is not None:
                kwargs["supports_response"] = supports_response
            self.hass.services.async_register(
                DOMAIN,
                service_name,
                handler,
                **kwargs,
            )

        _register(
            REBOOT_CORE_SERVICE_NAME,
            self.async_reboot_core_service,
            DEVICE_ONLY_SCHEMA,
        )
        _register(
            RELOAD_CONFIG_SERVICE_NAME,
            self.async_reload_config_service,
            DEVICE_ONLY_SCHEMA,
        )
        _register(
            FILTER_CONNECTION_SERVICE_NAME,
            self.async_filter_connection_service,
            FILTER_CONNECTION_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )
        _register(
            GET_LATENCY_SERVICE_NAME,
            self.async_get_latency_service,
            GET_LATENCY_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
        _register(
            UNFIX_PROXY_SERVICE_NAME,
            self.async_unfix_proxy_service,
            UNFIX_PROXY_SCHEMA,
        )
        _register(
            DNS_QUERY_SERVICE_NAME,
            self.async_dns_query_service,
            DNS_QUERY_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
        _register(
            GET_RULE_SERVICE_NAME,
            self.async_get_rule_service,
            GET_RULE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
        _register(
            API_CALL_SERVICE_NAME,
            self.async_api_call_service,
            API_CALL_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    def _get_coordinator(self, device_id: str) -> ClashControllerCoordinator:
        """Get the corresponding coordinator with given device_id."""

        dev_reg = dr.async_get(self.hass)
        device = dev_reg.async_get(device_id)
        config_entry = (
            self.hass.config_entries.async_get_entry(device.config_entry_id)
            if device is not None
            else None
        )
        if (
            config_entry is None
            or config_entry.domain != DOMAIN
            or config_entry.state is not ConfigEntryState.LOADED
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_device",
            )
        return config_entry.runtime_data.coordinator

    @staticmethod
    def _require_capability(
        coordinator: ClashControllerCoordinator,
        capability: str,
        action: str,
    ) -> None:
        capabilities = coordinator.api.capabilities or {}
        if not capabilities.get(capability, False):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_action",
                translation_placeholders={"action": action},
            )

    @staticmethod
    def _action_error(translation_key: str, err: Exception) -> HomeAssistantError:
        """Create a translated action execution error."""
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=translation_key,
            translation_placeholders={"error": str(err)},
        )

    async def async_reboot_core_service(self, service_call: ServiceCall) -> None:
        """Execute service call for rebooting core."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])
        self._require_capability(coordinator, "restart", "Core restart")

        try:
            await coordinator.api.async_request("POST", "restart")
        except Exception as err:
            raise self._action_error("reboot_failed", err) from err

    async def async_reload_config_service(self, service_call: ServiceCall) -> None:
        """Reload the selected core's current configuration file."""
        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])
        try:
            await coordinator.api.async_request("PUT", "configs", json_data={})
        except Exception as err:
            raise self._action_error("reload_config_failed", err) from err

    async def async_filter_connection_service(
        self, service_call: ServiceCall
    ) -> ServiceResponse:
        """Execute service call for filtering connection."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])

        def parse_filter(key):
            value_str = service_call.data.get(key)
            return (
                {item.strip().lower() for item in value_str.split(",") if item.strip()}
                if value_str
                else None
            )

        def filter_connection(conn):
            meta = conn.get("metadata", {})
            host = meta.get("host", "").lower()
            src_ip = meta.get("sourceIP", "").lower()
            des_ip = meta.get("destinationIP", "").lower()
            if hosts and not any(h in host for h in hosts):
                return False
            if src_hosts and not any(h in src_ip for h in src_hosts):
                return False
            if des_hosts and not any(h in des_ip for h in des_hosts):
                return False
            return True

        async def delete_connection(conn_id):
            async with semaphore:
                await coordinator.api.async_request(
                    "DELETE",
                    f"connections/{conn_id}",
                )

        hosts = parse_filter(HOST_KEYWORD)
        src_hosts = parse_filter(SRC_HOSTNAME_KEYWORD)
        des_hosts = parse_filter(DES_HOSTNAME_KEYWORD)
        close_connection = service_call.data.get(CLOSE_CONNECTION, False)

        try:
            response = await coordinator.api.async_request("GET", "connections")
        except Exception as err:
            raise self._action_error("connections_failed", err) from err

        connections = response.get("connections", []) or []
        filtered_connections = [conn for conn in connections if filter_connection(conn)]

        service_response = {
            "connection_number": len(filtered_connections),
            "connection_closed": close_connection,
            "connections": filtered_connections,
        }

        if not close_connection:
            return service_response

        try:
            if hosts or src_hosts or des_hosts:
                semaphore = asyncio.Semaphore(coordinator.concurrent_connections)
                await asyncio.gather(*[
                    delete_connection(conn["id"]) for conn in filtered_connections
                ])
            else:
                await coordinator.api.async_request(
                    "DELETE",
                    "connections",
                )
        except Exception as err:
            raise self._action_error("close_connections_failed", err) from err

        return service_response

    async def async_get_latency_service(
        self, service_call: ServiceCall
    ) -> ServiceResponse:
        """Execute service call for getting latency."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])

        def sort_group(data: dict) -> dict:
            if not data:
                return {"fastest_node": None,"latency": []}
            sorted_items = sorted(data.items(), key=lambda x: x[1])
            return {
                "fastest_node": sorted_items[0][0],
                "latency": sorted_items
            }
        
        group = service_call.data.get(GROUP_NAME, "")
        node = service_call.data.get(NODE_NAME, "")
        if bool(group) ^ bool(node) is False:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_latency_target",
            )

        capability = "group_delay" if group else "proxy_delay"
        self._require_capability(coordinator, capability, "Latency testing")

        params = {
            "url": service_call.data.get(TEST_URL, "https://www.gstatic.com/generate_204"),
            "timeout": service_call.data.get(TEST_TIMEOUT, 5000),
        }
        if group and KEEP_FIXED in service_call.data:
            params["keep-fixed"] = "true" if service_call.data[KEEP_FIXED] else "false"

        try:
            response = await coordinator.api.async_request(
                method="GET",
                endpoint=(
                    f"group/{quote(group, safe='')}/delay"
                    if group
                    else f"proxies/{quote(node, safe='')}/delay"
                ),
                params=params,
            )
        except Exception as err:
            raise self._action_error("latency_failed", err) from err
        
        if group:
            return sort_group(response)
        else:
            return {"latency": {node: response.get("delay", [])}}

    async def async_unfix_proxy_service(self, service_call: ServiceCall) -> None:
        """Clear a group's fixed selection without running a latency test."""
        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])
        group = service_call.data[GROUP_NAME]
        try:
            await coordinator.api.async_request(
                "DELETE", f"proxies/{quote(group, safe='')}"
            )
        except Exception as err:
            raise self._action_error("unfix_proxy_failed", err) from err
        await coordinator.async_request_refresh()

    async def async_dns_query_service(
        self, service_call: ServiceCall
    ) -> ServiceResponse:
        """Execute service call for performing a DNS query."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])

        domain_name = service_call.data.get(DOMAIN_NAME, "")
        record_type = service_call.data.get(RECORD_TYPE, "A")

        try:
            return await coordinator.api.async_request(
                method="GET",
                endpoint="dns/query",
                params={"name": domain_name,"type": record_type},
            )
        except Exception as err:
            raise self._action_error("dns_query_failed", err) from err

    async def async_get_rule_service(
        self, service_call: ServiceCall
    ) -> ServiceResponse:
        """Execute service call for performing a DNS query."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])

        def parse_filter(key):
            value_str = service_call.data.get(key)
            return (
                {item.strip().lower() for item in value_str.split(",") if item.strip()}
                if value_str
                else None
            )

        def filter_rule(rule):
            rule_type = rule.get("type", "").lower()
            rule_payload = rule.get("payload", "").lower()
            rule_proxy = rule.get("proxy", "").lower()
            if rule_types and not any(h in rule_type for h in rule_types):
                return False
            if rule_payloads and not any(h in rule_payload for h in rule_payloads):
                return False
            if rule_proxys and not any(h in rule_proxy for h in rule_proxys):
                return False
            return True

        rule_types = parse_filter(RULE_TYPE)
        rule_payloads = parse_filter(RULE_PAYLOAD)
        rule_proxys = parse_filter(RULE_PROXY)

        try:
            response = await coordinator.api.async_request(method="GET",endpoint="rules")
        except Exception as err:
            raise self._action_error("rules_failed", err) from err

        rules = response.get("rules", [])
        filtered_rules = [rule for rule in rules if filter_rule(rule)]
        service_response = {"rules": filtered_rules}

        return service_response

    async def async_api_call_service(
        self, service_call: ServiceCall
    ) -> ServiceResponse:
        """Execute service call for calling API."""

        coordinator = self._get_coordinator(service_call.data[CONF_DEVICE_ID])

        def to_dict(input_str: str, field: str):
            if not input_str:
                return {}
            try:
                data = json.loads(input_str)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_json",
                    translation_placeholders={"field": field},
                ) from err
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_json",
                translation_placeholders={"field": field},
            )

        method = service_call.data.get(API_METHOD, "GET")
        endpoint = service_call.data.get(API_ENDPOINT, "")
        read_line = service_call.data.get(API_READ_LINE, 0)
        params = to_dict(service_call.data.get(API_PARAMS, "") or "", "api_params")
        data = to_dict(service_call.data.get(API_DATA, "") or "", "api_data")
        
        try:
            response = await coordinator.api.async_request(
                method=method,
                endpoint=endpoint,
                params=params,
                json_data=data,
                read_line=read_line,
            )
        except Exception as err:
            raise self._action_error("api_call_failed", err) from err
        
        return {"response": response}
