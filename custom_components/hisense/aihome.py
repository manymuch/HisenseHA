"""Shared AIHome account, discovery and device transport."""

import asyncio
import base64
import hashlib
import json
import logging
import math
import time
import uuid
from collections import Counter

from aiohttp import ClientError
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import ROOM_CONTROLLER_MODEL, ROOM_CONTROLLER_TYPE
from .profiles import HEAT_PUMP, UNKNOWN, device_profile

_LOGGER = logging.getLogger(__name__)

_PORTAL_APP_KEY = "commonweb"
_PORTAL_APP_SECRET = "MORZRbkuiWxjp+SM4vR_GxY4pZxLZ6rn"
_PORTAL_AES_IV = _PORTAL_APP_SECRET[:16].encode("ascii")


class HiSenseLogin:
    def __init__(self, session):
        self.session = session
        self.customer_id = ""
        self.unsupported = []

    async def login(self, username, password):
        body_data = {
            "loginName": _HiSenseDevice._encrypt(username),
            "signature": _HiSenseDevice._encrypt(password),
            "serverCode": "9501",
            "distributeId": "2001",
            "termType": 2,
        }
        body = json.dumps(body_data, separators=(",", ":"), ensure_ascii=False)
        params = {
            "lastUpdateTime": "0",
            "version": "1.0",
            "deviceType": "2",
            "appType": "100",
            "versionCode": "101",
            "adaptertRank": "720",
            "_": str(_HiSenseDevice._timestamp()),
        }
        headers = {
            "Content-Type": "application/json; charset=UTF-8",
            "appKey": _PORTAL_APP_KEY,
            "X-Sign-For": _HiSenseDevice._sign(body),
        }
        async with self.session.post(
            "https://portal-account.hismarttv.com/mobile/se/signon",
            timeout=30,
            headers=headers,
            data=body,
            params=params,
        ) as response:
            if response.status in (401, 403):
                return None
            response.raise_for_status()
            result = await response.json()

        if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
            raise ValueError("Invalid login response")
        data = result["data"]
        if data.get("resultCode") not in (0, "0"):
            return None
        token_info = data.get("tokenInfo")
        if not isinstance(token_info, dict):
            raise ValueError("Missing AIHome login tokens")
        access_token = token_info.get("token")
        refresh_token = token_info.get("refreshToken")
        customer_id = (
            token_info.get("customerId") or data.get("customerId") or result.get("customerId")
        )
        if not access_token or not customer_id:
            raise ValueError("Incomplete AIHome login response")
        self.customer_id = str(customer_id)
        return str(access_token), refresh_token, self.customer_id

    async def get_home_select_options(self, access_token, customer_id=None):
        customer_id = str(customer_id or self.customer_id)
        body = await _HiSenseDevice._post(
            self.session, access_token, customer_id, "/4.0/iot/home/list", {}
        )
        if not _HiSenseDevice._success(body):
            return None
        homes = (body.get("payload") or {}).get("homes") or []
        options = {}
        for home in homes:
            if not isinstance(home, dict):
                continue
            home_id = home.get("id") or home.get("homeId")
            if not home_id:
                continue
            name = str(home.get("name") or home.get("homeName") or "").strip()
            options[str(home_id)] = name or str(home_id)
        return options

    async def get_all_devices(self, access_token, home_id, refresh_token, customer_id=None):
        customer_id = str(customer_id or self.customer_id)
        body = await _HiSenseDevice._post(
            self.session,
            access_token,
            customer_id,
            "/4.0/iot/devices/list",
            {"homeId": str(home_id)},
        )
        if not _HiSenseDevice._success(body):
            return None

        self.unsupported.clear()
        devices = {}
        raw_labels = {}
        for device in (body.get("payload") or {}).get("devices") or []:
            if not isinstance(device, dict):
                continue
            raw_id = device.get("deviceId")
            if type(raw_id) not in (str, int) or not str(raw_id).strip():
                continue
            device_id = str(raw_id).strip()
            product = device.get("product")
            if not isinstance(product, dict):
                product = {}
                device = {**device, "product": product}
            device_type, model = device_profile(device)
            category = device.get("categoryCode")
            product_code = product.get("code") or device.get("productCode")
            if device_type is None:
                self.unsupported.append({"category": category, "product": product_code})
                device_type = UNKNOWN
            partner = device.get("partner")
            if not isinstance(partner, dict):
                partner = {}
            partner_id = str(partner.get("id") or device.get("partnerId") or "1001")
            device_name = str(
                device.get("deviceName") or device.get("name") or product.get("name") or ""
            ).strip()
            nickname = None
            if device_type in (ROOM_CONTROLLER_TYPE, UNKNOWN, HEAT_PUMP):
                nickname = str(device.get("nickname") or "").strip()
                device_name = nickname or device_name
                if not device_name and device_type != ROOM_CONTROLLER_TYPE:
                    device_name = str(device.get("deviceTypeName") or product_code or category or "")
            wifi_id = device.get("wifiId")
            if not wifi_id and device_type == "热水器":
                wifi_id = device.get("comModuleId")
            label = device_name or device_id
            raw_labels[device_id] = label
            devices[device_id] = {
                "device_id": device_id,
                "wifi_id": str(wifi_id or ""),
                "home_id": str(home_id),
                "refresh_token": refresh_token,
                "access_token": str(access_token),
                "customer_id": customer_id,
                "partner_id": partner_id,
                "device_type": device_type,
                "category": category,
                "model": model,
                "product": product_code,
                "device_type_name": str(
                    device.get("deviceTypeName")
                    or product.get("name")
                    or device.get("categoryCode")
                    or device_type
                ),
                "device_name": device_name,
                "device_code": str(
                    device.get("deviceCode")
                    or product_code
                    or (ROOM_CONTROLLER_MODEL if device_type == ROOM_CONTROLLER_TYPE else "")
                ),
                "label": label,
            }

            if nickname is not None:
                devices[device_id]["nickname"] = nickname

        counts = Counter(raw_labels.values())
        positions = Counter()
        for device_id, label in raw_labels.items():
            if counts[label] > 1:
                device = devices[device_id]
                if device["device_type"] in (UNKNOWN, HEAT_PUMP):
                    positions[label] += 1
                    device["label"] = f"{label} ({positions[label]})"
                    continue
                suffix = (
                    device_id if device["device_type"] == ROOM_CONTROLLER_TYPE else device_id[-6:]
                )
                device["label"] = f"{label} ({suffix})"
        return devices

    async def get_device_wifi_id_and_labels(
        self, access_token, home_id, device_keywords="空调", customer_id=None
    ):
        devices = await self.get_all_devices(access_token, home_id, None, customer_id)
        if devices is None:
            return None
        selected = {
            device_id: info
            for device_id, info in devices.items()
            if device_keywords in info.get("device_type_name", "")
            or device_keywords in info.get("device_type", "")
        }
        return (
            {device_id: info.get("wifi_id", "") for device_id, info in selected.items()},
            {device_id: info.get("label", device_id) for device_id, info in selected.items()},
        )


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _as_number(value):
    try:
        number = float(value)
        if not math.isfinite(number):
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return int(number) if number.is_integer() else number


def _as_bool(value):
    if isinstance(value, str):
        return value.lower() in {"1", "true", "on"}
    return bool(value)


def _as_flag(value) -> bool | None:
    """Treat unsupported markers and non-binary fields as unknown."""
    if str(value).lower() in ("0", "off", "false"):
        return False
    if str(value).lower() in ("1", "on", "true"):
        return True
    return None


class AIHomeAuthError(Exception):
    """The account requires new credentials."""


class AIHomeAccount:
    """One token pair and one sign-in lock for every home on this account."""

    def __init__(
        self, session, username, password, access_token, refresh_token, customer_id, lock=None
    ):
        self.session = session
        self.username = username
        self.password = password
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.customer_id = str(customer_id or "")
        self.lock = lock or asyncio.Lock()
        self.listeners = set()
        self.rejected = False

    async def refresh(self, force=False, previous_token=None):
        if self.rejected:
            raise AIHomeAuthError
        if self.access_token and not force:
            return True
        async with self.lock:
            if self.access_token and (
                not force or (previous_token is not None and self.access_token != previous_token)
            ):
                return True
            if self.rejected or not self.username or not self.password:
                raise AIHomeAuthError
            tokens = await HiSenseLogin(self.session).login(self.username, self.password)
            if not tokens or (self.customer_id and self.customer_id != tokens[2]):
                self.rejected = True
                raise AIHomeAuthError
            self.access_token, self.refresh_token, self.customer_id = tokens
            for listener in tuple(self.listeners):
                listener(*tokens)
            return True


class _HiSenseDevice:
    BASE_URL = "https://iot-aihome.hismarttv.com"
    READ_SOURCE_TYPE = 3
    CONTROL_APP_VERSION = "6.2.18.7"
    CONTROL_SOURCE_TYPE = 20
    CONTROL_SOURCE_NAME = "smartlifeAppH5"
    POWER_SOURCE_NAME = "smartlifeApp"
    LABEL_BATCH_SAVE_PATH = "/4.0/iot/devices/label/batchSave"
    BUZZER_SOUND_LABEL = "buzzer_sound"
    PENDING_CONTROL_TTL = 8.0
    ENERGY_TODAY_PATH = "/4.0/smartHome/databoard/aircondition/todayenergy"

    @staticmethod
    def _encrypt(value: str) -> str:
        raw = value.encode("utf-8")
        padding = 16 - len(raw) % 16
        cipher = Cipher(
            algorithms.AES(_PORTAL_APP_SECRET.encode("ascii")),
            modes.CBC(_PORTAL_AES_IV),
        )
        encryptor = cipher.encryptor()
        encrypted = encryptor.update(raw + bytes([padding]) * padding)
        return base64.b64encode(encrypted + encryptor.finalize()).decode("ascii")

    @staticmethod
    def _sign(body: str) -> str:
        digest = hashlib.md5(
            (body + _PORTAL_APP_SECRET).encode("utf-8"), usedforsecurity=False
        ).digest()
        return base64.b64encode(digest).decode("ascii")

    @staticmethod
    def _timestamp() -> int:
        return int(time.time() * 1000)

    @staticmethod
    def _stringify(value):
        if isinstance(value, dict):
            return {str(key): _HiSenseDevice._stringify(item) for key, item in value.items()}
        if isinstance(value, list):
            return [_HiSenseDevice._stringify(item) for item in value]
        if isinstance(value, (bool, int, float)):
            return str(value)
        return value

    @classmethod
    def _action(cls, command: str, params: dict) -> dict:
        if not isinstance(command, str) or not command:
            raise ValueError("AIHome action command must be a non-empty string")
        if not isinstance(params, dict) or not params:
            raise ValueError("AIHome action params must be a non-empty mapping")
        return {"command": command, "params": cls._stringify(params)}

    @classmethod
    def _request_body(
        cls,
        access_token: str,
        customer_id: str,
        payload,
        *,
        execute=False,
        device_id="",
        partner_id="1001",
        source_name=None,
    ) -> str:
        if execute:
            if not isinstance(payload, list) or not payload:
                raise ValueError("AIHome execute actions must be a non-empty list")
            body = {
                "appVersion": cls.CONTROL_APP_VERSION,
                "payload": {
                    "exclusionFlag": 1,
                    "sourceType": cls.CONTROL_SOURCE_TYPE,
                    "customerId": str(customer_id),
                    "partnerId": str(partner_id),
                    "deviceId": str(device_id),
                    "actions": payload,
                },
                "appType": 1,
                "header": {"messageId": str(uuid.uuid4())},
                "sourceName": source_name or cls.CONTROL_SOURCE_NAME,
                "accessToken": access_token,
            }
        else:
            body = {
                "lastUpdateTime": 0,
                "accessToken": access_token,
                "appVersion": "",
                "openId": "",
                "version": "1.0",
                "deviceType": 2,
                "appType": 100,
                "versionCode": "101",
                "adaptertRank": 720,
                "_": cls._timestamp(),
                "header": {"messageId": str(uuid.uuid4())},
                "payload": {
                    "customerId": str(customer_id),
                    "sourceType": cls.READ_SOURCE_TYPE,
                    **payload,
                },
            }
        return json.dumps(body, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def _headers(cls, body: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json; charset=UTF-8",
            "Accept": "application/json",
            "User-Agent": "okhttp/4.10.0",
            "appKey": _PORTAL_APP_KEY,
            "X-Sign-For": cls._sign(body),
        }

    @staticmethod
    def _success(body: dict) -> bool:
        return (
            isinstance(body, dict)
            and body.get("httpCode") not in (401, 403)
            and isinstance(body.get("payload"), dict)
            and body["payload"].get("status") == "SUCCESS"
        )

    @classmethod
    async def _post(
        cls,
        session,
        access_token: str,
        customer_id: str,
        path: str,
        payload,
        *,
        execute=False,
        device_id="",
        partner_id="1001",
        source_name=None,
    ) -> dict:
        body = cls._request_body(
            access_token,
            customer_id,
            payload,
            execute=execute,
            device_id=device_id,
            partner_id=partner_id,
            source_name=source_name,
        )
        return await cls._post_raw(session, path, body)

    @classmethod
    async def _post_raw(cls, session, path: str, body: str) -> dict:
        async with session.post(
            f"{cls.BASE_URL}{path}",
            timeout=30,
            headers=cls._headers(body),
            data=body,
        ) as response:
            if response.status in (401, 403):
                return {"httpCode": response.status}
            response.raise_for_status()
            result = await response.json()
            if not isinstance(result, dict):
                raise ValueError("Invalid AIHome response")
            return result

    @classmethod
    async def _post_parameters(cls, session, path: str, parameters: dict) -> dict:
        """Post the flat parameter body used by the dashboard endpoints."""
        body = json.dumps(parameters, separators=(",", ":"), ensure_ascii=False)
        return await cls._post_raw(session, path, body)

    @classmethod
    def _label_request_body(
        cls,
        access_token: str,
        device_id: str,
        partner_id: str,
        label_key: str,
        label_value,
    ) -> str:
        body = {
            "accessToken": access_token,
            "deviceId": str(device_id),
            "header": {
                "languageId": 0,
                "messageId": str(uuid.uuid4()),
                "timestamp": cls._timestamp(),
            },
            "appVersion": cls.CONTROL_APP_VERSION,
            "payload": {
                "labels": [
                    {
                        "partnerId": str(partner_id),
                        "devId": str(device_id),
                        "labelKey": str(label_key),
                        "labelValue": str(label_value),
                    }
                ]
            },
        }
        return json.dumps(body, separators=(",", ":"), ensure_ascii=False)

    def __init__(
        self,
        wifi_id,
        device_id,
        refresh_token,
        session,
        device_name="",
        entity_name="",
        *,
        home_id="",
        cloud_device_id=None,
        access_token=None,
        customer_id="",
        partner_id="1001",
        username="",
        password="",
        on_token_refresh=None,
        token_lock=None,
        account=None,
        model=None,
    ):
        self.wifi_id = wifi_id
        self.device_id = device_id
        self.cloud_device_id = cloud_device_id or device_id
        self.home_id = str(home_id or "")
        self.account = account or AIHomeAccount(
            session, username, password, access_token, refresh_token, customer_id, token_lock
        )
        if on_token_refresh:
            self.account.listeners.add(on_token_refresh)
        self.partner_id = str(partner_id or "1001")
        self.session = session
        self.device_name = device_name
        self.entity_name = entity_name
        self.model = model
        self.status = {}
        self.state_keys = set()
        self._pending_status = {}
        self.on_auth_failure = None

    @property
    def access_token(self):
        return self.account.access_token

    @property
    def refresh_token(self):
        return self.account.refresh_token

    @property
    def customer_id(self):
        return self.account.customer_id

    async def refresh(self, *, force=False, previous_token=None):
        return await self.account.refresh(force, previous_token)

    async def _authorized_request(self, request):
        """Retry once only when the API explicitly rejects the current token."""
        await self.refresh()
        token = self.access_token
        result = await request(token)
        if self._auth_failure(result):
            await self.refresh(force=True, previous_token=token)
            result = await request(self.access_token)
            if self._auth_failure(result):
                self.account.rejected = True
                raise AIHomeAuthError
        return result

    @staticmethod
    def _auth_failure(body) -> bool:
        if not isinstance(body, dict):
            return False
        payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        response = body.get("response") if isinstance(body.get("response"), dict) else {}
        fields = (body, payload, response)
        codes = {
            str(node[key]).lower()
            for node in fields
            for key in ("errorCode", "resultCode", "httpCode")
            if node.get(key) is not None
        }
        if codes & {"401", "403"}:
            return True
        if payload.get("status") == "SUCCESS":
            return False
        reason = " ".join(
            str(node.get(key, ""))
            for node in fields
            for key in ("status", "errorCode", "errorDesc", "message", "desc")
        ).lower()
        return any(
            word in reason
            for word in ("token", "unauthoriz", "authentication", "登录过期", "令牌", "鉴权")
        )

    async def _control_request(self, request, *, label=False):
        try:
            result = await self._authorized_request(request)
        except AIHomeAuthError:
            if self.on_auth_failure:
                self.on_auth_failure()
            return False
        except (ClientError, TimeoutError, ValueError):
            _LOGGER.warning("AIHome control request failed")
            return False
        return self._success(result) or (label and self._label_success(result))

    async def _send_aihome_action(self, command, params, *, source_name=None):
        action = self._action(command, params)

        async def execute(token):
            return await self._post(
                self.session,
                token,
                self.customer_id,
                "/4.0/iot/devices/execute",
                [action],
                execute=True,
                device_id=self.cloud_device_id,
                partner_id=self.partner_id,
                source_name=source_name,
            )

        return await self._control_request(execute)

    async def _set_action(self, command, params, updates, *, source_name=None):
        """Keep accepted values until the device reports them or the grace period ends."""
        if not await self._send_aihome_action(command, params, source_name=source_name):
            return False
        self._set_pending_status(updates)
        return True

    async def _set_power(self, enabled):
        return await self._set_action(
            "connector.device.command.Power",
            {"onAndOff": {"code": "On" if enabled else "Off"}},
            {"power_on": enabled},
            source_name=self.POWER_SOURCE_NAME,
        )

    async def _send_aihome_label(self, label_key: str, label_value) -> bool:
        async def save(token):
            body = self._label_request_body(
                token, self.cloud_device_id, self.partner_id, label_key, label_value
            )
            return await self._post_raw(self.session, self.LABEL_BATCH_SAVE_PATH, body)

        return await self._control_request(save, label=True)

    def _response_summary(self, body) -> dict:
        """Return a safe failure summary without tokens or signatures."""
        if not isinstance(body, dict):
            return {"response_type": type(body).__name__}
        payload = body.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        response = body.get("response")
        if not isinstance(response, dict):
            response = {}
        error_desc = payload.get("errorDesc") or response.get("desc") or body.get("desc")
        if error_desc is not None:
            error_desc = str(error_desc)[:300]
            for secret in (self.access_token, self.refresh_token):
                if secret:
                    error_desc = error_desc.replace(str(secret), "[redacted]")
        return {
            "status": payload.get("status"),
            "httpCode": body.get("httpCode"),
            "errorCode": (
                payload.get("errorCode") or response.get("resultCode") or body.get("resultCode")
            ),
            "errorDesc": error_desc,
        }

    @staticmethod
    def _label_success(body: dict) -> bool:
        if not isinstance(body, dict):
            return False
        result_code = body.get("resultCode")
        if result_code in (0, "0"):
            return True
        payload = body.get("payload") or {}
        return isinstance(payload, dict) and payload.get("resultCode") in (0, "0")

    @staticmethod
    def _detail_states(result):
        """Return the named states map from a device detail response."""
        if not isinstance(result, dict):
            return None
        payload = result.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        device = payload.get("device")
        device = device if isinstance(device, dict) else {}
        states = device.get("states") or payload.get("states")
        return states if isinstance(states, dict) and states else None

    async def check_status(self):
        async def detail(token):
            return await self._post(
                self.session,
                token,
                self.customer_id,
                "/4.0/iot/devices/detail",
                {"deviceId": self.cloud_device_id, "partnerId": self.partner_id},
            )

        result = await self._authorized_request(detail)
        states = self._detail_states(result)
        if states:
            self.state_keys.update(states)
        return self._parse_detail(result)

    @property
    def pending_delay(self):
        """How long to wait before verifying unconfirmed optimistic state."""
        if not self._pending_status:
            return None
        return max(0, max(expiry for _, expiry in self._pending_status.values()) - time.monotonic())

    def _parse_detail(self, result):
        if not self._success(result):
            _LOGGER.debug("Hisense AIHome status failed: %s", self._response_summary(result))
            return None
        states = self._detail_states(result)
        if not states:
            return None
        fresh_keys = self._update_from_states(states) or set()
        if self._update_prompt_sound_from_detail(result):
            fresh_keys.add("prompt_sound")
        self._reconcile_pending_status(fresh_keys)
        return self.get_status()

    def _update_from_states(self, states: dict):
        updates = {key: states[key] for key in ("onlineStatus", "powerStatus") if key in states}
        self.status.update(updates)
        return set(updates)

    def _update_status_from_aihome(self, detail: dict):
        states = detail.get("states") or {}
        if not isinstance(states, dict):
            return False
        fresh_keys = self._update_from_states(states) or set()
        if self._update_prompt_sound_from_detail(detail):
            fresh_keys.add("prompt_sound")
        self._reconcile_pending_status(fresh_keys)
        return True

    @classmethod
    def _find_label_value(cls, node, label_key: str):
        if isinstance(node, dict):
            if node.get("labelKey") == label_key:
                return node.get("labelValue")
            # The device detail API uses key/value, while label writes use
            # labelKey/labelValue.
            if node.get("key") == label_key:
                return node.get("value")
            for value in node.values():
                found = cls._find_label_value(value, label_key)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for value in node:
                found = cls._find_label_value(value, label_key)
                if found is not None:
                    return found
        return None

    def _update_prompt_sound_from_detail(self, detail: dict) -> bool:
        label_value = self._find_label_value(detail, self.BUZZER_SOUND_LABEL)
        if label_value is None:
            return False
        self.status["prompt_sound"] = _as_bool(label_value)
        return True

    def _reconcile_pending_status(self, fresh_keys):
        now = time.monotonic()
        for key, (expected, expires_at) in list(self._pending_status.items()):
            if key not in fresh_keys:
                if now < expires_at:
                    self.status[key] = expected
                else:
                    self._pending_status.pop(key, None)
                    self.status.pop(key, None)
            elif self.status.get(key) == expected:
                self._pending_status.pop(key, None)
            elif now >= expires_at:
                self._pending_status.pop(key, None)
            else:
                self.status[key] = expected

    def _set_pending_status(self, updates: dict):
        expires_at = time.monotonic() + self.PENDING_CONTROL_TTL
        self.status.update(updates)
        for key, value in updates.items():
            self._pending_status[key] = (value, expires_at)

    def get_status(self):
        return dict(self.status)
