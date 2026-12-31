/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* The console side of WPA3. The chip does the handshake (see chip/). wlan is told that WPA3-only networks are WPA2, and
 * these hooks give the chip the password at the right moment and pass its answer back.
 *
 * Every function named hook_ is reached through a changed instruction in Nintendo's wlan, see tools/wlan_patch.py. If
 * no WPA3-only network is used, they only pass the call on. */
#include "../chip/a3/sec_wire.h"
#include "rsn.h"
#include "wlan.h"

enum { ERROR_INVALID = -22, CHIP_UNSUPPORTED = -23, CHIP_EVENT_SECURED = 46, METHOD_SAE = 8 };
enum { FIRMWARE_SIZE = 0x8e7d9, CHIP_RAM_BASE = 0x180000, CHIP_RAM_RESERVE = 0x1000, REASON_4WAY_TIMEOUT = 15 };

/* Written by one thread and read by others, so these are only used through get and put. */
static int chip_ready; /* the chip runs our code */
static int chip_configured; /* the chip may hold a password or "mfp", which must be cleared */
static int session;    /* the WPA3 connection, one of these: */
enum {
    SESSION_NONE,
    SESSION_JOINING, /* the chip has the password */
    SESSION_SECURED, /* the chip reported success, wlan doesn't know yet */
    SESSION_DONE,    /* wlan knows */
    SESSION_FAILED,
};

/* Used only by the supplicant's thread. */
static void *session_wpa_s; /* may be stale: only used if wlan still lists it */
static uint8_t session_bssid[6];
static struct {
    int active, h2e;
    const uint8_t *ssid, *bssid, *passphrase; /* wlan's own copies, valid during hook_associate */
    size_t ssid_len, passphrase_len;
    void *wpa_s;
} plan;

static int get(const int *p)
{
    return __atomic_load_n(p, __ATOMIC_ACQUIRE);
}

static void put(int *p, int value)
{
    __atomic_store_n(p, value, __ATOMIC_RELEASE);
}

/* The compiler may call these two even in freestanding code. */
void *memset(void *to, int value, size_t len)
{
    for (size_t i = 0; i < len; i++)
        ((uint8_t *)to)[i] = (uint8_t)value;
    return to;
}

void *memcpy(void *restrict to, const void *restrict from, size_t len)
{
    for (size_t i = 0; i < len; i++)
        ((uint8_t *)to)[i] = ((const uint8_t *)from)[i];
    return to;
}

static void wipe(void *p, size_t len)
{
    for (size_t i = 0; i < len; i++)
        ((volatile uint8_t *)p)[i] = 0;
}

static uint32_t read_be32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static bool same_address(const uint8_t *a, const uint8_t *b)
{
    for (size_t i = 0; i < 6; i++)
        if (a[i] != b[i])
            return false;
    return true;
}

/* ---- what wlan and the settings screen see ---- */

/* Replaces the calls to wlan_parse_rsn, except the two that check clients while we host. */
int hook_parse_rsn(const uint8_t *ie, size_t len, void *out)
{
    const int result = wlan_parse_rsn(ie, len, out);
    if (result == 0 && get(&chip_ready) && rsn_is_wpa3_only(ie, len)) {
        FIELD(int, out, PARSED_KEY_MGMT) |= 2;
        FIELD(int, out, PARSED_CAPABILITIES) &= ~0xc0;
        FIELD(int, out, PARSED_MGMT_CIPHER) = 0x20;
    }
    return result;
}

/* Replaces the memcpy of a network's elements into the list for nifm. */
void *hook_scan_copy(uint8_t *to, const uint8_t *from, size_t len)
{
    wlan_memcpy(to, from, len);
    if (get(&chip_ready))
        rsn_disguise_all(to, len);
    return to;
}

/* ---- connecting ---- */

/* Fills in plan if this connection is to a WPA3-only network. Returns an error if that can't work. */
static int make_plan(void *drv, const void *params)
{
    void *wpa_s = FIELD(void *, drv, DRV_WPA_S);
    if (!get(&chip_ready) || !wpa_s || CONST_FIELD(int, params, PARAMS_MODE) != 0)
        return 0;
    void *work = FIELD(void *, wpa_s, WPA_S_CONNECT_WORK);
    void *connection = work ? FIELD(void *, work, WORK_CONNECTION) : NULL;
    if (!connection)
        return 0;
    const uint8_t *bss = FIELD(const uint8_t *, connection, CONNECTION_BSS);
    const void *network = FIELD(const void *, connection, CONNECTION_NETWORK);
    if (!bss || !network)
        return 0;
    /* Is it really the connection that params describes? The router's address can be the copy in the saved network
     * instead of the one in bss: wlan uses that if it was asked to join without a scan ("force_skip_scan"). */
    const uint8_t *bssid = CONST_FIELD(const uint8_t *, params, PARAMS_BSSID);
    const uint8_t *ssid = CONST_FIELD(const uint8_t *, params, PARAMS_SSID);
    const size_t ssid_len = CONST_FIELD(size_t, params, PARAMS_SSID_LEN);
    if (!bssid || !same_address(bssid, bss + BSS_BSSID) || ssid != bss + BSS_SSID ||
        ssid_len != CONST_FIELD(size_t, bss, BSS_SSID_LEN))
        return 0;
    const uint8_t *rsn = wlan_bss_get_ie(bss, ELEMENT_RSN);
    if (!rsn || !rsn_is_wpa3_only(rsn, (size_t)rsn[1] + 2))
        return 0;

    const uint8_t *passphrase = CONST_FIELD(const uint8_t *, network, NETWORK_PASSPHRASE);
    size_t passphrase_len = 0;
    while (passphrase && passphrase_len < 64 && passphrase[passphrase_len])
        passphrase_len++;
    if (!ssid_len || ssid_len > 32 || passphrase_len < 8 || passphrase_len > 63)
        return ERROR_INVALID;

    const uint8_t *rsnxe = wlan_bss_get_ie(bss, ELEMENT_RSNXE);
    plan.h2e = rsnxe && rsnxe[1] >= 1 && (rsnxe[2] & 0x20);
    plan.ssid = ssid;
    plan.ssid_len = ssid_len;
    plan.bssid = bss + BSS_BSSID;
    plan.passphrase = passphrase;
    plan.passphrase_len = passphrase_len;
    plan.wpa_s = wpa_s;
    plan.active = 1;
    return 0;
}

static void start_message(struct switch_a3_sec_cfg *message, int op)
{
    memset(message, 0, sizeof *message);
    message->magic = SWITCH_A3_SEC_CFG_MAGIC;
    message->version = SWITCH_A3_SEC_CFG_VERSION;
    message->size = sizeof *message;
    message->op = (uint8_t)op;
}

/* Clears the password and session on the chip, or only its saved keys. */
static __attribute__((noinline)) int send_clear(void *wl, int ifidx, int op)
{
    struct switch_a3_sec_cfg message;
    start_message(&message, op);
    return wlan_iovar_set(wl, SWITCH_A3_SEC_IOVAR, ifidx, &message, sizeof message);
}

static __attribute__((noinline)) int send_plan(void *wl, int ifidx)
{
    /* Version 1, AES for everything, WPA3 (8), protected management frames required */
    static const uint8_t rsn_ie[28] = {0x30, 0x1a, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4,
                                       1, 0, 0, 0x0f, 0xac, 8, 0xc0, 0, 0, 0, 0, 0x0f, 0xac, 6};
    static const uint8_t rsnxe[3] = {ELEMENT_RSNXE, 1, 0x20};
    struct switch_a3_sec_cfg message;
    start_message(&message, SWITCH_A3_SEC_OP_CONFIGURE);
    message.akm = METHOD_SAE;
    message.flags = SWITCH_A3_SEC_FLAG_MFP_CAP | SWITCH_A3_SEC_FLAG_MFP_REQ;
    message.ssid_len = (uint8_t)plan.ssid_len;
    memcpy(message.ssid, plan.ssid, plan.ssid_len);
    message.key_len = (uint8_t)plan.passphrase_len;
    memcpy(message.key, plan.passphrase, plan.passphrase_len);
    message.rsn_ie_len = sizeof rsn_ie;
    memcpy(message.rsn_ie, rsn_ie, sizeof rsn_ie);
    if (plan.h2e) {
        message.flags |= SWITCH_A3_SEC_FLAG_SAE_H2E;
        message.rsnxe_len = sizeof rsnxe;
        memcpy(message.rsnxe, rsnxe, sizeof rsnxe);
    }
    const int result = wlan_iovar_set(wl, SWITCH_A3_SEC_IOVAR, ifidx, &message, sizeof message);
    wipe(&message, sizeof message);
    return result;
}

/* Turns WPA3 off again. Errors are ignored, but the chip stays marked so that the next connection retries. */
static void leave_wpa3(void *wl, int ifidx)
{
    put(&session, SESSION_NONE);
    if (!get(&chip_configured))
        return;
    /* Unmarked before sending: a join that another thread makes meanwhile marks it again, and that must stay. */
    put(&chip_configured, 0);
    const int clear = send_clear(wl, ifidx, SWITCH_A3_SEC_OP_CLEAR);
    const int mfp = wlan_iovar_set_int(wl, "mfp", 0, ifidx);
    if ((clear != 0 && clear != CHIP_UNSUPPORTED) || (mfp != 0 && mfp != CHIP_UNSUPPORTED))
        put(&chip_configured, 1);
}

static int enter_wpa3(void *wl, int ifidx)
{
    int result = wlan_iovar_set(wl, "wpaie", ifidx, NULL, 0); /* the chip builds its own */
    if (result != 0)
        return result;
    put(&chip_configured, 1);
    /* A key saved from an earlier connection would be refused if the router has restarted since. */
    result = send_clear(wl, ifidx, SWITCH_A3_SEC_OP_CLEAR_PMKSA);
    if (result == 0)
        result = send_plan(wl, ifidx);
    if (result == CHIP_UNSUPPORTED)
        put(&chip_ready, 0); /* show WPA3-only networks as unsupported from now on, as Nintendo does */
    if (result == 0)
        result = wlan_iovar_set_int(wl, "wsec", 4, ifidx); /* AES */
    if (result == 0)
        result = wlan_iovar_set_int(wl, "wpa_auth", 0x80, ifidx); /* WPA2 with a password, as the chip sees it */
    if (result == 0)
        result = wlan_iovar_set_int(wl, "auth", 0, ifidx); /* our code replaces the open login */
    if (result == 0) {
        result = wlan_iovar_set_int(wl, "mfp", 2, ifidx); /* protected management frames required */
        if (result == CHIP_UNSUPPORTED)
            put(&chip_ready, 0); /* every WPA3 join would fail here */
    }
    if (result != 0)
        return result;
    session_wpa_s = plan.wpa_s;
    memcpy(session_bssid, plan.bssid, sizeof session_bssid);
    put(&session, SESSION_JOINING);
    return 0;
}

/* Replaces both calls to wlan_associate. */
int hook_associate(void *drv, const void *params)
{
    put(&session, SESSION_NONE);
    int result = make_plan(drv, params);
    if (result != 0)
        return result;
    const int wpa3 = plan.active;
    result = wlan_associate(drv, params);
    wipe(&plan, sizeof plan);
    if (result != 0 && wpa3)
        leave_wpa3(FIELD(void *, drv, DRV_WL), FIELD(int, drv, DRV_IFIDX));
    return result;
}

/* Replaces the call to wlan_set_wep_key, the last step before the join command. An error stops the join. */
int hook_before_join(void *wl, int ifidx, void *request)
{
    /* Before the WEP key: turning WPA3 off deletes the chip's keys. */
    if (!plan.active && get(&chip_configured))
        leave_wpa3(wl, ifidx);
    const int result = wlan_set_wep_key(wl, ifidx, request);
    if (result != 0 || !plan.active)
        return result;
    return enter_wpa3(wl, ifidx); /* hook_associate cleans up after an error */
}

/* ---- opening a mode ---- */

/* Replaces the call to wlan_set_mode_param, which every mode goes through. It resets the security settings but not
 * "mfp", which hosting would inherit. This is called by another thread than the connection hooks. */
int hook_set_mode(void *wl, const char *ifname, int ifidx)
{
    const int result = wlan_set_mode_param(wl, ifname, ifidx);
    if (get(&chip_configured))
        leave_wpa3(wl, ifidx);
    return result;
}

/* ---- the chip's answer ---- */

/* A wrong WPA2 password is noticed after association, so wlan calls it that only if it heard of an association. Say so,
 * then the chip's "login failed" events that follow give the usual message. After association, the chip sends no such
 * events, and the connection must be ended here. */
static void report_wrong_password(void *wpa_s)
{
    typedef void (*report_fn)(void *wpa_s, int level, int news, const void *details, int details_len);
    enum { LEVEL_INFO = 3, NEWS_ASSOCIATED = 5 };
    if (FIELD(int, wpa_s, WPA_S_STATE) >= STATE_ASSOCIATED) {
        wlan_deauthenticate(wpa_s, REASON_4WAY_TIMEOUT);
        return;
    }
    const report_fn report = FIELD(report_fn, wpa_s, WPA_S_REPORT);
    if (report)
        report(wpa_s, LEVEL_INFO, NEWS_ASSOCIATED, NULL, 0);
}

/* The interface of the current session, if wlan still has it. ifidx: the only number accepted, or -1 for any. */
static void *session_node(void *interfaces, int ifidx)
{
    for (void *node = FIELD(void *, interfaces, NODE_NEXT); node && node != interfaces;
         node = FIELD(void *, node, NODE_NEXT))
        if (FIELD(void *, node, NODE_WPA_S) == session_wpa_s && (ifidx < 0 || FIELD(int, node, NODE_IFIDX) == ifidx))
            return node;
    return NULL;
}

/* The interface, if the event was sent by our chip code for the current WPA3 connection. */
static void *our_event_node(void *interfaces, const uint8_t *event)
{
    if (read_be32(event + EVENT_TYPE) != CHIP_EVENT_SECURED || get(&session) == SESSION_NONE)
        return NULL;
    if (read_be32(event + EVENT_DATA_LEN) < sizeof(struct switch_a3_sup_event))
        return NULL;
    struct switch_a3_sup_event data;
    memcpy(&data, event + EVENT_DATA, sizeof data);
    if (data.magic != SWITCH_A3_SUP_EVENT_MAGIC || data.akm != METHOD_SAE)
        return NULL;
    if (!same_address(event + EVENT_ADDRESS, session_bssid)) /* a late event may be about the previous router */
        return NULL;
    void *node = session_node(interfaces, event[EVENT_IFIDX]);
    /* No answer can come before the join is under way: such an event is left over from an earlier attempt. */
    return node && FIELD(int, session_wpa_s, WPA_S_STATE) >= STATE_ASSOCIATING ? node : NULL;
}

/* The event has no attempt number, so a success of an earlier attempt can arrive during this one. The chip clears
 * "keyed" with each new password and sets it before it reports success. */
static bool chip_is_keyed(void *node)
{
    struct switch_a3_sec_status status;
    memset(&status, 0, sizeof status);
    if (wlan_iovar_get(FIELD(void *, node, NODE_WL), SWITCH_A3_SEC_IOVAR, FIELD(int, node, NODE_IFIDX), &status,
                       sizeof status) != 0)
        return false;
    return status.magic == SWITCH_A3_SEC_CFG_MAGIC && status.version == SWITCH_A3_SEC_CFG_VERSION && status.keyed == 1;
}

/* Runs after every event. Ends the session with the connection, and passes on a success as soon as wlan can take it:
 * it does so only in this one state. */
static void update_session(void *interfaces)
{
    const int now = get(&session);
    if (now == SESSION_NONE)
        return;
    if (!session_node(interfaces, -1) || FIELD(int, session_wpa_s, WPA_S_STATE) < STATE_ASSOCIATING) {
        put(&session, SESSION_NONE);
    } else if (now == SESSION_SECURED && FIELD(int, session_wpa_s, WPA_S_STATE) == STATE_ASSOCIATED) {
        put(&session, SESSION_DONE);
        wlan_supplicant_event(session_wpa_s, EVENT_PORT_AUTHORIZED, NULL);
    }
}

/* Replaces the call to wlan_handle_event. */
void hook_chip_event(void *interfaces, const void *context, const uint8_t *event)
{
    void *node = our_event_node(interfaces, event);
    if (!node) {
        wlan_handle_event(interfaces, context, event);
    } else if (read_be32(event + EVENT_STATUS) == 0) {
        if (get(&session) != SESSION_DONE && chip_is_keyed(node))
            put(&session, SESSION_SECURED);
    } else if (!chip_is_keyed(node)) { /* otherwise it is left over from an earlier attempt, and this one is fine */
        put(&session, SESSION_FAILED);
        if (read_be32(event + EVENT_REASON) == SWITCH_A3_SUP_REASON_BAD_KEY)
            report_wrong_password(session_wpa_s);
    }
    update_session(interfaces);
}

/* Replaces wlan_receive_eapol. The chip handles the key messages of a WPA3 connection. If one reached the supplicant,
 * it would answer with the wrong key or give up after 10 seconds. */
void hook_receive_eapol(void *wpa_s, const uint8_t *sender, const uint8_t *frame, size_t len)
{
    if (get(&session) != SESSION_NONE && wpa_s == session_wpa_s && !FIELD(void *, wpa_s, WPA_S_AP) &&
        FIELD(int, wpa_s, WPA_S_STATE) >= STATE_ASSOCIATING)
        return;
    wlan_receive_eapol(wpa_s, sender, frame, len);
}

/* ---- sleep ---- */

/* Replaces the call to wlan_wake_on_wlan, a setting. Staying connected during sleep needs keys that only the chip has
 * with WPA3. Answering "off" selects Nintendo's normal sleep: disconnect, and connect again after waking up. This is
 * called by another thread. */
int hook_wake_on_wlan(void *settings)
{
    const int now = get(&session);
    return now == SESSION_NONE || now == SESSION_FAILED ? wlan_wake_on_wlan(settings) : 0;
}

/* ---- loading the chip code ---- */

/* Called by hook_firmware_loaded in start.S, on every start of the chip. Writes our code behind the firmware image in
 * chip memory, in the same way as wlan writes the image: whole aligned 8-byte writes where possible, single bytes at
 * both ends. Returns 0 if the chip's memory is not as expected. */
int chip_code_load(void *bus)
{
    extern const uint8_t chip_code[], chip_code_end[];
    put(&chip_ready, 0);
    put(&session, SESSION_NONE); /* the chip starts fresh */
    put(&chip_configured, 0);

    uint8_t *window = FIELD(uint8_t *, bus, BUS_WINDOW);
    const size_t needed = FIRMWARE_SIZE + (size_t)(chip_code_end - chip_code) + CHIP_RAM_RESERVE;
    if (FIELD(uint32_t, bus, BUS_RAM_SIZE) < needed || FIELD(int32_t, bus, BUS_RAM_BASE) != CHIP_RAM_BASE)
        return 0;
    size_t at = CHIP_RAM_BASE + FIRMWARE_SIZE;
    for (const uint8_t *from = chip_code; from < chip_code_end;) {
        if (at % 8 == 0 && chip_code_end - from >= 8) {
            uint64_t value;
            memcpy(&value, from, 8);
            *(volatile uint64_t *)(window + at) = value;
            at += 8, from += 8;
        } else {
            *(volatile uint8_t *)(window + at) = *from;
            at++, from++;
        }
    }
    put(&chip_ready, 1);
    return 1;
}
