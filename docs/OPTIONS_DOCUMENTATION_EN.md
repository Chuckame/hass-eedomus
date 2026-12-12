# 📖 Eedomus Integration Configuration Options Documentation

This document explains each parameter available in the eedomus integration configuration interface.

## 🔧 Main Parameters

### api_host
**Type**: String (IP Address)
**Example**: `192.168.1.100`

The local IP address of your eedomus box. This address allows Home Assistant to communicate directly with your box to retrieve device states and send commands.

**Where to find it**:
- In your eedomus box web interface
- Section "Network" or "System Information"

**Example value**: `192.168.1.100`

---

### api_user
**Type**: String (Username)
**Example**: `your_email@example.com`

Your eedomus account API username. This username is required to authenticate requests sent to the eedomus box.

**Where to find it**:
1. Log in to your eedomus box web interface
2. Go to "My Account" > "API Credentials"
3. Copy the API username

**Important**: This username is different from your regular login email.

---

### api_secret
**Type**: String (Password)
**Example**: `your_api_password`

The API password associated with your eedomus account. This field is secured and masked in the interface.

**Where to find it**:
- In the same section as the API username ("My Account" > "API Credentials")

**Important**: This password is different from your regular login password.

---

### enable_api_eedomus
**Type**: Boolean
**Default value**: `True`

Enables or disables polling of your eedomus box local APIs. When enabled, Home Assistant can:
- Retrieve device states (sensors, actuators, etc.)
- Send commands to devices
- Synchronize states between eedomus and Home Assistant

**Recommendation**: Keep this option enabled for normal integration operation.

---

### enable_api_proxy
**Type**: Boolean
**Default value**: `False`

Enables the API proxy that allows your eedomus box to query Home Assistant and directly manipulate Home Assistant entities. This option enables:
- Triggering Home Assistant automations from eedomus scenarios
- Acting on Home Assistant entities from your eedomus box
- Integrating Home Assistant devices into eedomus scenarios

**Use cases**:
- Create an eedomus scenario that turns on a Home Assistant light
- Trigger a Home Assistant automation from an eedomus detector

---

### scan_interval
**Type**: Integer (seconds)
**Default value**: `300` (5 minutes)
**Minimum**: `5`

Determines how frequently Home Assistant polls your eedomus box to update device states. A poll is a single request, whatever the number of peripherals. Names, rooms, value lists and batteries are read about every 10 minutes, whatever the interval.

**Optimization**:
- **Short interval** (5-60s): Better responsiveness, but increases box load
- **Long interval** (300-600s): Less load, but less frequent updates
- **Recommended balance**: 300 seconds (5 minutes) for most installations

**Note**: The peripherals for which the box calls the webhook (see the README) don't depend on this interval.

---

### http_request_timeout
**Type**: Integer (seconds)
**Default value**: `10`
**Recommended range**: `5-30`

Determines the maximum wait time for an eedomus API response before considering the request failed.

**When to adjust**:
- **Increase** (15-30s): If your network is slow or unstable
- **Decrease** (5-10s): If you want faster failure detection

**Positioning**: This parameter is now placed right below `scan_interval` for better logical organization, as both are related to API requests.

---

### enable_set_value_retry
**Type**: Boolean
**Default value**: `True`

Enables automatic retry functionality when sending a value to a device fails (e.g., unauthorized value).

**How it works**:
1. First attempt with the requested value
2. If fails, uses the closest allowed value
3. Maximum number of attempts defined by `max_retries`

**Recommendation**: Keep enabled for better compatibility with devices having value constraints.

---

### max_retries
**Type**: Integer
**Default value**: `3`
**Recommended range**: `1-5`

Maximum number of attempts to send a value to a device in case of initial failure.

**Example**: If you try to set brightness to 45% but the device only accepts 0%, 25%, 50%, 75%, 100%, the integration will try:
1. 45% (fails)
2. 50% (closest allowed value)

---

### enable_webhook
**Type**: Boolean
**Default value**: `True`

Enables webhooks for bidirectional communication between eedomus and Home Assistant. Allows:
- Instant state refresh
- Triggering Home Assistant actions from eedomus
- More responsive integration

Also registers the webhook whose URL is shown in the options form (see the README).

---

### webhook_box_only
**Type**: Boolean
**Default value**: `True`

Only accepts calls to the webhook of the options form from the IP address of the box (`api_host`). Turn it off if the box reaches Home Assistant through a proxy or another network: the secret URL is then the only protection.

---

### api_proxy_disable_security
**Type**: Boolean
**Default value**: `False`

**⚠️ Use with caution**

Disables source IP address verification for API Proxy requests. Can be useful for:
- Local testing
- Allowing other local network machines

**Risk**: Disabling this security may expose your installation to unauthorized requests.

---

### php_fallback_enabled
**Type**: Boolean
**Default value**: `False`

Enables the use of a PHP script to bypass certain eedomus API limitations, particularly for setting values not listed in default options.

**Requires**: A working PHP web server on the same host as Home Assistant.

---

### php_fallback_script_name
**Type**: String
**Default value**: `"fallback.php"`

Name of the PHP script used for fallback. Must be placed in a directory accessible by your web server.

---

### php_fallback_timeout
**Type**: Integer (seconds)
**Default value**: `5`

Maximum wait time for the PHP fallback script response.

---

### included_peripherals
**Type**: List of peripherals (API codes)
**Default value**: `[]` (every peripheral)

When not empty, only these peripherals are in Home Assistant, with their children (a module and its channels, an RGBW light and its colors). Every other one is handled like an ignored peripheral, and `ignored_peripherals` still applies on top. Saving the options removes from Home Assistant everything not selected (entities, device, history import state); its history in Home Assistant starts again if it comes back. A peripheral added later on the box is not included, unless it is the child of a selected one. Empty the list to get everything back. Nothing is ever deleted on the box. See the README.

---

### ignored_peripherals
**Type**: List of peripherals (API codes)
**Default value**: `[]`

Peripherals kept out of Home Assistant: no entity, no history import; what Home Assistant already has of them is removed when the options are saved. Nothing is ever deleted on the box. See the README.

---

## 🎯 Best Practices

1. **Start with default values** for most parameters
2. **Adjust scan_interval** based on your responsiveness needs and box load
3. **Enable advanced options** (webhook, API proxy) only if needed
4. **Monitor logs** after changes to detect issues
5. **Test changes** one by one to identify impacts

## 📚 Additional Documentation

For more information about the eedomus integration:
- [Official Documentation](https://github.com/Dan4Jer/hass-eedomus)
- [Home Assistant Forum](https://community.home-assistant.io/)
- [GitHub Issues](https://github.com/Dan4Jer/hass-eedomus/issues)

---

*Automatically generated documentation - Last updated: 2026*
