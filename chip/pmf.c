/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* With PMF the firmware's management receive function (0x19a58c) drops every protected frame except authentication, so
 * the router's requests to start A-MPDU never arrive. A protected action, deauthentication or disassociation frame from
 * the WPA3 router is decrypted here (CCMP-128, IEEE 802.11 12.5.3) and passed on as an unprotected frame. Every other
 * frame, and any that fails a check, goes on exactly as it arrived.
 *
 * The other direction: the ROM can encrypt our own such frames (wlc_mfp_tx_ucast), but the firmware's replacements for
 * two ROM functions leave out what starts it, so the router ignores our answers. We put both back: the station's PMF flag
 * when the key is installed, and the call when a frame is queued. */
#include "pmf.h"
#include "a3/abi.h"
#ifdef NXWLAN_RXLOG
#include "rxlog.h"
#endif

enum { PLCP = 6, HEADER = 24, HTC = 4, CCMP = 8, MIC = 8, FCS = 4, ROUNDS = 10, KEYS = 16 * (ROUNDS + 1) };
enum { BODY_MIN = 2, BODY_MAX = 512 }; /* a reason code, or category and action; our limit */
enum { FC_TYPE = 0x000f, FC_SUBTYPE = 0x00f0, FC_DS = 0x0300, FC_MORE_FRAGMENTS = 0x0400, FC_RETRY = 0x0800,
       FC_POWER = 0x1000, FC_MORE_DATA = 0x2000, FC_PROTECTED = 0x4000, FC_ORDER = 0x8000 };
enum { AUTH = 0xb0, ACTION = 0xd0, DEAUTH = 0xc0, DISASSOC = 0xa0 };
enum { AKM_SAE = 8, CIPHER_AES_CCM = 4 };

struct packet { /* the firmware's packet header, as in a3/rx.c */
    uint32_t private_words[2];
    uint8_t *data;
    uint16_t length, flags;
    uint32_t private_word;
    uint16_t next, link;
};
_Static_assert(offsetof(struct packet, data) == 8 && offsetof(struct packet, next) == 20, "packet header");

static struct {
    void *wlc;
    uint8_t armed; /* the current setting is a WPA3 one */
    uint8_t keyed; /* round_key, router, own and last_pn are valid */
    uint8_t router[6], own[6];
    uint8_t round_key[KEYS]; /* the first 16 bytes are the pairwise key itself */
    uint64_t last_pn;        /* highest packet number accepted on a management frame with this key */
} pmf;

/* AES-128 encryption, FIPS 197. CCM needs no decryption. The table lookups are indexed by secret data; the chip's code
 * and data are in tightly coupled memory without a data cache, so their timing should not depend on the index. */
static const uint8_t sbox[256] = {
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
};

static uint8_t times2(uint8_t x)
{
    return (uint8_t)(x << 1 ^ (x >> 7) * 0x1b);
}

static void expand_key(const uint8_t key[16])
{
    uint8_t *k = pmf.round_key, rcon = 1;
    for (unsigned i = 0; i < 16; i++)
        k[i] = key[i];
    for (unsigned i = 16; i < KEYS; i += 4) {
        uint8_t t[4] = {k[i - 4], k[i - 3], k[i - 2], k[i - 1]};
        if (!(i & 15)) {
            const uint8_t first = t[0];
            t[0] = sbox[t[1]] ^ rcon;
            t[1] = sbox[t[2]];
            t[2] = sbox[t[3]];
            t[3] = sbox[first];
            rcon = times2(rcon);
        }
        for (unsigned j = 0; j < 4; j++)
            k[i + j] = k[i + j - 16] ^ t[j];
    }
}

/* Encrypts one block in place. */
static void encrypt(uint8_t block[16])
{
    const uint8_t *k = pmf.round_key;
    for (unsigned i = 0; i < 16; i++)
        block[i] ^= k[i];
    for (unsigned round = 1; round <= ROUNDS; round++) {
        uint8_t s[16];
        for (unsigned i = 0; i < 16; i++) /* SubBytes and ShiftRows */
            s[i] = sbox[block[(5 * i) & 15]];
        for (unsigned c = 0; c < 16; c += 4) {
            const uint8_t all = s[c] ^ s[c + 1] ^ s[c + 2] ^ s[c + 3];
            for (unsigned r = 0; r < 4; r++) /* MixColumns, not in the last round */
                block[c + r] = round < ROUNDS ? (uint8_t)(s[c + r] ^ all ^ times2(s[c + r] ^ s[c + ((r + 1) & 3)])) : s[c + r];
        }
        for (unsigned i = 0; i < 16; i++)
            block[i] ^= k[16 * round + i];
    }
}

/* CCM with an 8-byte MIC and a 2-byte length (RFC 3610). `aad` is the length-prefixed data, padded to 32 bytes.
 * Decrypts `length` bytes from `from` and checks them against the MIC that follows. Writes the plaintext to `to` only
 * if `to` is given. `to` may be the same as `from` or below it. */
static int ccm_open(const uint8_t nonce[13], const uint8_t aad[32], const uint8_t *from, unsigned length, uint8_t *to)
{
    uint8_t mac[16], stream[16];
    const uint8_t *mic = from + length;
    for (unsigned i = 0; i < 13; i++)
        mac[1 + i] = nonce[i];
    mac[0] = 0x59; /* has AAD, MIC of 8 bytes, length in 2 */
    mac[14] = (uint8_t)(length >> 8);
    mac[15] = (uint8_t)length;
    encrypt(mac);
    for (unsigned i = 0; i < 32; i++) {
        mac[i & 15] ^= aad[i];
        if ((i & 15) == 15)
            encrypt(mac);
    }
    for (unsigned at = 0; at < length; at += 16) {
        stream[0] = 1;
        for (unsigned i = 0; i < 13; i++)
            stream[1 + i] = nonce[i];
        stream[14] = 0;
        stream[15] = (uint8_t)(at / 16 + 1);
        encrypt(stream);
        for (unsigned i = 0; i < 16 && at + i < length; i++) {
            const uint8_t plain = from[at + i] ^ stream[i];
            mac[i] ^= plain;
            if (to)
                to[at + i] = plain;
        }
        encrypt(mac);
    }
    if (to)
        return 1;
    stream[0] = 1;
    for (unsigned i = 0; i < 13; i++)
        stream[1 + i] = nonce[i];
    stream[14] = stream[15] = 0;
    encrypt(stream);
    uint8_t differs = 0;
    for (unsigned i = 0; i < MIC; i++) /* the same time whichever byte is wrong */
        differs |= (uint8_t)(mac[i] ^ stream[i] ^ mic[i]);
    return !differs;
}

static int same(const uint8_t *a, const uint8_t *b, unsigned n)
{
    uint8_t differs = 0;
    for (unsigned i = 0; i < n; i++)
        differs |= (uint8_t)(a[i] ^ b[i]);
    return !differs;
}

enum result { IGNORED, NOT_HANDLED, DECRYPTED, BAD_MIC, REPLAYED };

static enum result receive(void *wlc, const uint8_t *status, struct packet *packet)
{
    uint8_t *data = packet->data;
    const unsigned length = packet->length;
    if (length < PLCP + 2)
        return IGNORED;
    uint8_t *frame = data + PLCP;
    const unsigned fc = (unsigned)(frame[0] | frame[1] << 8);
    /* Protected management, other than authentication. */
    if ((fc & (FC_PROTECTED | 0x000c)) != FC_PROTECTED || (fc & FC_SUBTYPE) == AUTH)
        return IGNORED;
    const unsigned subtype = fc & FC_SUBTYPE;
    const unsigned header = HEADER + (fc & FC_ORDER ? HTC : 0);
    if (!pmf.keyed || wlc != pmf.wlc || (fc & (FC_TYPE | FC_DS | FC_MORE_FRAGMENTS)) ||
        (subtype != ACTION && subtype != DEAUTH && subtype != DISASSOC))
        return NOT_HANDLED;
    /* The whole frame must be here, in one piece. */
    if (packet->next || packet->link || (packet->flags & 0x2000 && *(const uint16_t *)((const uint8_t *)packet + 80)))
        return NOT_HANDLED;
    if (length < PLCP + header + CCMP + BODY_MIN + MIC + FCS || length > PLCP + header + CCMP + BODY_MAX + MIC + FCS)
        return NOT_HANDLED;
    const unsigned n = length - (PLCP + header + CCMP + MIC + FCS);
    const uint8_t *ccmp = frame + header;
    /* To us, from the router, in its own network; fragment 0; extended IV, key id 0. */
    if (!same(frame + 4, pmf.own, 6) || !same(frame + 10, pmf.router, 6) || !same(frame + 16, pmf.router, 6) ||
        (frame[22] & 15) || (ccmp[3] & 0xe0) != 0x20)
        return NOT_HANDLED;

    uint8_t nonce[13], aad[32];
    const uint8_t pn[6] = {ccmp[7], ccmp[6], ccmp[5], ccmp[4], ccmp[1], ccmp[0]}; /* PN5 first */
    uint64_t number = 0;
    nonce[0] = 0x10; /* management frame, priority 0 */
    for (unsigned i = 0; i < 6; i++) {
        nonce[1 + i] = frame[10 + i];
        nonce[7 + i] = pn[i];
        number = number << 8 | pn[i];
    }
    if (number <= pmf.last_pn)
        return REPLAYED;
    const unsigned masked = fc & ~(unsigned)(FC_RETRY | FC_POWER | FC_MORE_DATA);
    for (unsigned i = 0; i < 32; i++)
        aad[i] = 0;
    aad[1] = 22; /* length of what follows */
    aad[2] = (uint8_t)masked;
    aad[3] = (uint8_t)(masked >> 8);
    for (unsigned i = 0; i < 18; i++)
        aad[4 + i] = frame[4 + i];
    aad[22] = frame[22] & 15; /* fragment number only */
    if (!ccm_open(nonce, aad, ccmp + CCMP, n, 0))
        return BAD_MIC;
    pmf.last_pn = number;

    /* The firmware skips an HT control field only for an HT frame (receive status +4). For any other it would take the
     * field as the start of the content, so then we remove it. */
    unsigned kept = header;
    if (header != HEADER && (status[4] & 3) != 2) {
        kept = HEADER;
        frame[1] &= (uint8_t)~(FC_ORDER >> 8);
    }
    ccm_open(nonce, aad, ccmp + CCMP, n, frame + kept);
    frame[1] &= (uint8_t)~(FC_PROTECTED >> 8);
    for (unsigned i = 0; i < FCS; i++) /* the firmware only subtracts its length */
        frame[kept + n + i] = ccmp[CCMP + n + MIC + i];
    packet->length = (uint16_t)(PLCP + kept + n + FCS);
    return DECRYPTED;
}

/* What the firmware passes to 0x19a58c, apart from these: r1 = osh. There are no arguments on the stack. */
void pmf_receive(void *wlc, void *osh, const uint8_t *status, struct packet *packet);

void pmf_receive(void *wlc, void *osh, const uint8_t *status, struct packet *packet)
{
    (void)osh;
#ifdef NXWLAN_RXLOG
    rxlog_note(wlc, 0, status, packet); /* records the frame as it arrived */
    const enum result result = receive(wlc, status, packet);
    if (result != IGNORED)
        rxlog_result(result == DECRYPTED ? RXLOG_DECRYPTED : result == BAD_MIC ? RXLOG_BAD_MIC :
                     result == REPLAYED ? RXLOG_REPLAYED : RXLOG_NOT_HANDLED);
    if (result == DECRYPTED)
        rxlog_decrypted(wlc, packet);
#else
    receive(wlc, status, packet);
#endif
}

/* Replaces the tail branch at 0x19d180. Only r0-r3, r12 and lr may change in a call, and they are put back. */
__attribute__((naked, section(".text.pmf_entry"))) void pmf_entry(void)
{
    __asm__ volatile("push {r0-r3, r12, lr}\n"
                     "bl pmf_receive\n"
                     "pop {r0-r3, r12, lr}\n"
                     "ldr pc, =0x19a58d\n"
                     ".ltorg\n");
}

void pmf_wipe(void)
{
    for (volatile uint8_t *at = (volatile uint8_t *)&pmf; at < (volatile uint8_t *)(&pmf + 1); at++)
        *at = 0;
}

void pmf_setting(const struct switch_a3_sec_cfg *cfg)
{
    if (cfg->op == SWITCH_A3_SEC_OP_CLEAR_PMKSA) /* leaves the session as it is */
        return;
    pmf_wipe();
    pmf.armed = cfg->op == SWITCH_A3_SEC_OP_CONFIGURE && cfg->akm == AKM_SAE;
}

enum { CFG_WSEC = 80, CFG_AP = 6, SCB_FLAGS = 8, SCB_CFG = 16, SCB_ADDRESS = 20, PMF_ON = 0x200, WLC_MFP = 0x68c };

/* From now on the ROM leaves room for the CCMP header in our unicast action, deauthentication and disassociation frames,
 * and marks them. In the ROM the code for the association response sets the station's flag (0x3f482), if the router and
 * the "mfp" setting agree. The firmware clears it when the station is reset (0x192378). The network's flag is normally
 * there already, from "mfp", but the firmware's code for "wsec" (0x196fc4) would drop it. `peer` is the address inside the
 * station's record: a3/security.c passes it so, and the record's link to its network confirms it. */
static void protect_ours(uint8_t *bsscfg, const uint8_t *peer)
{
    uint8_t *scb = (uint8_t *)(uintptr_t)peer - SCB_ADDRESS;
    if (((uintptr_t)scb & 3) || *(uint8_t **)(scb + SCB_CFG) != bsscfg || bsscfg[CFG_AP])
        return;
    *(uint32_t *)(bsscfg + CFG_WSEC) |= PMF_ON;
    *(uint32_t *)(scb + SCB_FLAGS) |= PMF_ON;
}

/* A management frame is about to be queued: the step that the firmware's 0x197754 lacks and the ROM's 0x28a80 has.
 * Returns 0 if the frame must not be sent. */
int pmf_transmit(void *wlc, struct packet *packet);

int pmf_transmit(void *wlc, struct packet *packet)
{
    enum { MARKED = 0x20000000 };
    typedef int (*protect_fn)(void *mfp, struct packet *packet, void *scb);
    const protect_fn rom_mfp_tx_ucast = (protect_fn)0x5d24d;
    const uint32_t *words = (const uint32_t *)packet; /* 6: the packet's flags, 10: its station */
    void *mfp = *(void **)((uint8_t *)wlc + WLC_MFP);
    if (!(words[6] & MARKED) || (packet->data[4] & 1) || !mfp)
        return 1;
    /* Without a key the ROM reports success but leaves the frame as it is, with a gap where the CCMP header belongs. */
    const int sent = rom_mfp_tx_ucast(mfp, packet, (void *)(uintptr_t)words[10]) == 0 &&
                     packet->data[1] & FC_PROTECTED >> 8;
#ifdef NXWLAN_RXLOG
    rxlog_sent(sent);
#endif
    return sent;
}

/* Replaces the call to 0x1a360 at 0x1977d4, and makes it. If the frame could not be encrypted it goes to the function's
 * own code for frames it can't send (0x197832), which frees it. */
__attribute__((naked, section(".text.pmf_tx_entry"))) void pmf_tx_entry(void)
{
    __asm__ volatile("push {r0-r3, r12, lr}\n"
                     "bl pmf_transmit\n"
                     "cmp r0, #0\n"
                     "pop {r0-r3, r12, lr}\n"
                     "beq 1f\n"
                     "ldr pc, =0x1a361\n"
                     "1: ldr pc, =0x197833\n"
                     ".ltorg\n");
}

/* The linker sends a3/security.c's call here (--wrap), so that we see the pairwise key it gives the hardware. */
void __real_switch_a3_wpa_plumb_tk(void *wlc, void *bsscfg, const uint8_t *tk, uint32_t tk_len, uint32_t cipher,
                                   const uint8_t *peer);
void __wrap_switch_a3_wpa_plumb_tk(void *wlc, void *bsscfg, const uint8_t *tk, uint32_t tk_len, uint32_t cipher,
                                   const uint8_t *peer);

void __wrap_switch_a3_wpa_plumb_tk(void *wlc, void *bsscfg, const uint8_t *tk, uint32_t tk_len, uint32_t cipher,
                                   const uint8_t *peer)
{
    __real_switch_a3_wpa_plumb_tk(wlc, bsscfg, tk, tk_len, cipher, peer);
    if (!pmf.armed || tk_len != 16 || cipher != CIPHER_AES_CCM)
        return;
    /* The same key again (a repeated message 3) must not let old packet numbers back in. */
    if (!(pmf.keyed && same(pmf.round_key, tk, 16) && same(pmf.router, peer, 6)))
        pmf.last_pn = 0;
    expand_key(tk);
    for (unsigned i = 0; i < 6; i++) {
        pmf.router[i] = peer[i];
        pmf.own[i] = ((const uint8_t *)bsscfg)[0xde + i];
    }
    pmf.wlc = wlc;
    pmf.keyed = 1;
    protect_ours(bsscfg, peer);
}
