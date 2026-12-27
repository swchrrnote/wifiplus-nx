// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Speed-test responder. The PC connects to us and drives every test over a text control
// connection; test traffic only ever goes to the PC that opened that connection.
#include "probe.h"
#include <errno.h>
#include <stdarg.h>
#include <fcntl.h>
#include <malloc.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <poll.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#define MAX_STREAMS 4
#define MAX_SECS 60
#define IO_SIZE (256 * 1024)
#define DGRAM 1472
#define BATCH 32
#define SAMPLE_NS 500000000ULL

typedef enum { Job_TcpRecv, Job_TcpSend, Job_UdpRecv, Job_UdpSend } JobKind;

typedef struct {
    JobKind kind;
    int fd;
    u8 *buf;
    Thread thread;
    bool started;
    int err;
} Job;

static Thread s_thread;
static bool s_running;
static atomic_ullong s_bytes, s_packets, s_errors;
static atomic_uint s_max_seq;
static atomic_ullong s_first, s_last; // ticks of first and last datagram
static atomic_bool s_halt;            // stops data jobs
static atomic_bool s_mmsg_ok;

static u64 now_ns(void) { return armTicksToNs(armGetSystemTick()); }

static void set_timeouts(int fd, int ms) {
    struct timeval tv = { ms / 1000, (ms % 1000) * 1000 };
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
}

// Horizon refuses sizes above its own limit and keeps the small default, so step down.
static void set_buffer(int fd, int opt, int size) {
    for (; size >= 64 * 1024; size /= 2)
        if (!setsockopt(fd, SOL_SOCKET, opt, &size, sizeof(size))) return;
}

static bool would_block(int e) { return e == EAGAIN || e == EWOULDBLOCK || e == EINTR || e == ETIMEDOUT; }

static int wait_readable(int fd, int ms) { // returns early if the app is closing
    while (ms > 0 && !g_stop) {
        int step = ms > 200 ? 200 : ms;
        struct pollfd p = { .fd = fd, .events = POLLIN };
        int r = poll(&p, 1, step);
        if (r) return r;
        ms -= step;
    }
    return 0;
}

static bool send_all(int fd, const void *data, size_t n) {
    const u8 *p = data;
    int stalls = 0;
    while (n && !g_stop) {
        ssize_t r = send(fd, p, n, 0);
        if (r > 0) { p += r; n -= (size_t)r; stalls = 0; continue; }
        if (r < 0 && would_block(errno) && ++stalls < 20) continue;
        return false;
    }
    return n == 0;
}

static void count_datagram(const u8 *d, size_t n) {
    u64 t = armGetSystemTick();
    unsigned long long zero = 0;
    atomic_compare_exchange_strong(&s_first, &zero, t);
    atomic_store(&s_last, t);
    atomic_fetch_add(&s_bytes, n);
    atomic_fetch_add(&s_packets, 1);
    if (n >= 4) {
        u32 seq;
        memcpy(&seq, d, 4);
        seq = ntohl(seq) + 1;
        unsigned cur = atomic_load(&s_max_seq);
        while (seq > cur && !atomic_compare_exchange_weak(&s_max_seq, &cur, seq));
    }
}

static void job_main(void *arg) {
    Job *j = arg;
    struct mmsghdr msg[BATCH];
    struct iovec iov[BATCH];
    if (j->kind == Job_UdpRecv || j->kind == Job_UdpSend) {
        memset(msg, 0, sizeof(msg));
        for (int i = 0; i < BATCH; i++) {
            iov[i] = (struct iovec){ j->buf + i * 2048, j->kind == Job_UdpRecv ? 2048 : DGRAM };
            msg[i].msg_hdr.msg_iov = &iov[i];
            msg[i].msg_hdr.msg_iovlen = 1;
        }
    }
    while (!g_stop) {
        ssize_t r = 0;
        switch (j->kind) {
        case Job_TcpRecv: // runs until the PC closes, so nothing is left in flight
            r = recv(j->fd, j->buf, IO_SIZE, 0);
            if (r == 0) return;
            if (r > 0) atomic_fetch_add(&s_bytes, (u64)r);
            else if (atomic_load(&s_halt) && would_block(errno)) return;
            break;
        case Job_TcpSend:
            if (atomic_load(&s_halt)) { shutdown(j->fd, SHUT_WR); return; }
            r = send(j->fd, j->buf, IO_SIZE, 0);
            if (r > 0) atomic_fetch_add(&s_bytes, (u64)r);
            break;
        case Job_UdpRecv:
            if (atomic_load(&s_halt)) return;
            if (atomic_load(&s_mmsg_ok)) {
                int n = recvmmsg(j->fd, msg, BATCH, MSG_WAITFORONE, NULL);
                if (n < 0 && !would_block(errno)) { atomic_store(&s_mmsg_ok, false); continue; }
                for (int i = 0; i < n; i++) count_datagram(j->buf + i * 2048, msg[i].msg_len);
                r = n;
            } else {
                r = recv(j->fd, j->buf, 2048, 0);
                if (r > 0) count_datagram(j->buf, (size_t)r);
            }
            break;
        case Job_UdpSend:
            if (atomic_load(&s_halt)) return;
            r = send(j->fd, j->buf, DGRAM, 0);
            if (r > 0) { atomic_fetch_add(&s_bytes, (u64)r); atomic_fetch_add(&s_packets, 1); }
            else if (r < 0) { atomic_fetch_add(&s_errors, 1); svcSleepThread(200000); r = 0; }
            break;
        }
        if (r < 0 && !would_block(errno)) { j->err = errno; return; }
    }
}

static void reset_counters(void) {
    atomic_store(&s_bytes, 0);
    atomic_store(&s_packets, 0);
    atomic_store(&s_errors, 0);
    atomic_store(&s_max_seq, 0);
    atomic_store(&s_first, 0);
    atomic_store(&s_last, 0);
    atomic_store(&s_halt, false);
    atomic_store(&s_mmsg_ok, true);
}

static bool job_start(Job *j, int index) {
    // Spread over the cores this process may use.
    u64 mask = 0;
    int core = -2;
    if (R_SUCCEEDED(svcGetInfo(&mask, InfoType_CoreMask, CUR_PROCESS_HANDLE, 0)) && mask) {
        int want = index % __builtin_popcountll(mask);
        for (int c = 0; c < 64; c++)
            if ((mask >> c) & 1 && want-- == 0) { core = c; break; }
    }
    j->buf = memalign(0x1000, IO_SIZE);
    if (!j->buf) return false;
    memset(j->buf, 0x5A, IO_SIZE);
    if (R_FAILED(threadCreate(&j->thread, job_main, j, NULL, 0x8000, 0x2C, core))) return false;
    if (R_FAILED(threadStart(&j->thread))) { threadClose(&j->thread); return false; }
    j->started = true;
    return true;
}

static int jobs_finish(Job *jobs, int n) {
    int err = 0;
    for (int i = 0; i < n; i++) {
        if (jobs[i].started) { threadWaitForExit(&jobs[i].thread); threadClose(&jobs[i].thread); }
        if (jobs[i].err) err = jobs[i].err;
        free(jobs[i].buf);
    }
    return err;
}

static int bind_socket(int type, int port, int rcvbuf, int sndbuf) {
    int fd = socket(AF_INET, type, 0);
    if (fd < 0) return -1;
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    // Must be set before listen() so the TCP window scale is negotiated correctly.
    if (rcvbuf > 0) set_buffer(fd, SO_RCVBUF, rcvbuf);
    if (sndbuf > 0) set_buffer(fd, SO_SNDBUF, sndbuf);
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_ANY) };
    if (bind(fd, (struct sockaddr *)&a, sizeof(a)) || (type == SOCK_STREAM && listen(fd, MAX_STREAMS + 1))) {
        int e = errno;
        close(fd);
        errno = e;
        return -1;
    }
    return fd;
}

static int sock_buf(int fd, int opt) {
    int v = -1;
    socklen_t l = sizeof(v);
    getsockopt(fd, SOL_SOCKET, opt, &v, &l);
    return v;
}

static void reply(int c, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void reply(int c, const char *fmt, ...) {
    char line[2048];
    va_list va;
    va_start(va, fmt);
    int n = vsnprintf(line, sizeof(line) - 1, fmt, va);
    va_end(va);
    if (n < 0) return;
    if (n > (int)sizeof(line) - 2) n = sizeof(line) - 2;
    line[n++] = '\n';
    send_all(c, line, (size_t)n);
}

// Reads one '\n'-terminated line. Returns false if the PC left or nothing came in time.
static bool read_line(int c, char *dst, size_t size, int ms) {
    size_t n = 0;
    while (n < size - 1) {
        if (wait_readable(c, ms) <= 0) return false;
        ssize_t r = recv(c, dst + n, 1, 0);
        if (r < 0 && would_block(errno)) continue;
        if (r <= 0) return false;
        if (dst[n] == '\n') { dst[n] = 0; return true; }
        n++;
    }
    return false;
}

static void test_tcp(int c, struct in_addr peer, bool down, int streams, int secs, int bufsize) {
    int l = bind_socket(SOCK_STREAM, DATA_PORT, down ? bufsize : 0, down ? 0 : bufsize);
    if (l < 0) { reply(c, "{\"error\":\"bind %d\"}", errno); return; }
    reply(c, "{\"ready\":true}");
    Job jobs[MAX_STREAMS];
    memset(jobs, 0, sizeof(jobs));
    int n = 0, actual = -1;
    while (n < streams && wait_readable(l, 5000) > 0) {
        struct sockaddr_in a;
        socklen_t al = sizeof(a);
        int fd = accept(l, (struct sockaddr *)&a, &al);
        if (fd < 0) break;
        if (a.sin_addr.s_addr != peer.s_addr) { close(fd); continue; }
        set_timeouts(fd, 1000);
        if (bufsize > 0) set_buffer(fd, down ? SO_RCVBUF : SO_SNDBUF, bufsize);
        jobs[n++] = (Job){ .kind = down ? Job_TcpRecv : Job_TcpSend, .fd = fd };
        actual = sock_buf(fd, down ? SO_RCVBUF : SO_SNDBUF);
    }
    close(l);
    reset_counters();
    bool ok = n == streams;
    for (int i = 0; ok && i < n; i++) ok = job_start(&jobs[i], i);
    if (!ok) {
        atomic_store(&s_halt, true);
        for (int i = 0; i < n; i++) shutdown(jobs[i].fd, SHUT_RDWR);
        jobs_finish(jobs, n);
        for (int i = 0; i < n; i++) close(jobs[i].fd);
        reply(c, "{\"error\":\"only %d of %d streams started\"}", n, streams);
        return;
    }

    u64 begin = now_ns();
    while (!atomic_load(&s_bytes) && !g_stop && now_ns() - begin < 5000000000ULL) svcSleepThread(1000000);
    char samples[1400] = "";
    size_t sl = 0;
    u64 t0 = now_ns(), tp = t0, bp = atomic_load(&s_bytes), t1 = 0, b1 = 0;
    // The first second is TCP ramp-up, so the average starts after it.
    for (int i = 0; i < secs * 2 && !g_stop; i++) {
        svcSleepThread(SAMPLE_NS);
        u64 t = now_ns(), b = atomic_load(&s_bytes);
        if (sl < sizeof(samples) - 16)
            sl += snprintf(samples + sl, sizeof(samples) - sl, "%s%.1f", sl ? "," : "", (double)(b - bp) * 8000.0 / (double)(t - tp));
        tp = t;
        bp = b;
        if (i == 1) { t1 = t; b1 = b; }
    }
    double mbps = tp > t1 && t1 ? (double)(bp - b1) * 8000.0 / (double)(tp - t1) : 0;
    atomic_store(&s_halt, true);
    int err = jobs_finish(jobs, n);
    for (int i = 0; i < n; i++) close(jobs[i].fd);
    reply(c, "{\"mbps\":%.1f,\"bufsize\":%d,\"errno\":%d,\"samples\":[%s]}", mbps, actual, err, samples);
    ui_log("TCP %s x%d, buffer %d: %.1f Mbit/s", down ? "download" : "upload", streams, actual, mbps);
}

static void test_udp_down(int c, int secs, bool batch) {
    int fd = bind_socket(SOCK_DGRAM, DATA_PORT, 1024 * 1024, 0);
    if (fd < 0) { reply(c, "{\"error\":\"bind %d\"}", errno); return; }
    set_timeouts(fd, 200);
    reset_counters();
    atomic_store(&s_mmsg_ok, batch);
    Job jobs[2] = { { .kind = Job_UdpRecv, .fd = fd }, { .kind = Job_UdpRecv, .fd = fd } };
    int actual = sock_buf(fd, SO_RCVBUF);
    if (!job_start(&jobs[0], 0) || !job_start(&jobs[1], 1)) reply(c, "{\"error\":\"threads\"}");
    else {
        reply(c, "{\"ready\":true}");
        char line[64];
        read_line(c, line, sizeof(line), (secs + 10) * 1000); // PC says it has finished sending
        svcSleepThread(300000000ULL);
        u64 a = atomic_load(&s_first), b = atomic_load(&s_last);
        double ns = (double)armTicksToNs(b - a);
        double mbps = ns > 0 ? (double)atomic_load(&s_bytes) * 8000.0 / ns : 0;
        reply(c, "{\"mbps\":%.1f,\"packets\":%llu,\"max_seq\":%u,\"bufsize\":%d,\"batched\":%s}", mbps,
            atomic_load(&s_packets), atomic_load(&s_max_seq), actual, atomic_load(&s_mmsg_ok) ? "true" : "false");
        ui_log("UDP download: %.1f Mbit/s received", mbps);
    }
    atomic_store(&s_halt, true);
    jobs_finish(jobs, 2);
    close(fd);
}

// Waits for the PC's first datagram, which also opens its firewall for our replies.
static bool udp_connect_peer(int fd, struct in_addr peer) {
    for (int i = 0; i < 20; i++) {
        if (wait_readable(fd, 3000) <= 0) return false;
        struct sockaddr_in a;
        socklen_t al = sizeof(a);
        char b[64];
        if (recvfrom(fd, b, sizeof(b), 0, (struct sockaddr *)&a, &al) < 0) continue;
        if (a.sin_addr.s_addr == peer.s_addr) return connect(fd, (struct sockaddr *)&a, al) == 0;
    }
    return false;
}

static void test_udp_up(int c, struct in_addr peer, int secs) {
    int fd = bind_socket(SOCK_DGRAM, DATA_PORT, 0, 512 * 1024);
    if (fd < 0) { reply(c, "{\"error\":\"bind %d\"}", errno); return; }
    set_timeouts(fd, 200);
    reply(c, "{\"ready\":true}");
    if (!udp_connect_peer(fd, peer)) { close(fd); reply(c, "{\"error\":\"no hello\"}"); return; }
    reset_counters();
    Job jobs[2] = { { .kind = Job_UdpSend, .fd = fd }, { .kind = Job_UdpSend, .fd = fd } };
    bool ok = job_start(&jobs[0], 0) && job_start(&jobs[1], 1);
    u64 t0 = now_ns();
    while (ok && !g_stop && now_ns() - t0 < (u64)secs * 1000000000ULL) svcSleepThread(50000000);
    double mbps = (double)atomic_load(&s_bytes) * 8000.0 / (double)(now_ns() - t0);
    atomic_store(&s_halt, true);
    jobs_finish(jobs, 2);
    close(fd);
    if (!ok) { reply(c, "{\"error\":\"threads\"}"); return; }
    reply(c, "{\"offered_mbps\":%.1f,\"packets\":%llu,\"send_errors\":%llu}", mbps, atomic_load(&s_packets), atomic_load(&s_errors));
    ui_log("UDP upload: %.1f Mbit/s sent (the PC counts arrivals)", mbps);
}

static void test_echo(int c, struct in_addr peer) {
    int fd = bind_socket(SOCK_DGRAM, DATA_PORT, 0, 0);
    if (fd < 0) { reply(c, "{\"error\":\"bind %d\"}", errno); return; }
    set_timeouts(fd, 200);
    reply(c, "{\"ready\":true}");
    unsigned count = 0;
    u64 last = now_ns();
    while (!g_stop && now_ns() - last < 10000000000ULL) {
        struct pollfd p[2] = { { .fd = c, .events = POLLIN }, { .fd = fd, .events = POLLIN } };
        if (poll(p, 2, 200) <= 0) continue;
        if (p[1].revents & POLLIN) {
            struct sockaddr_in a;
            socklen_t al = sizeof(a);
            char b[256];
            ssize_t r = recvfrom(fd, b, sizeof(b), 0, (struct sockaddr *)&a, &al);
            if (r > 0 && a.sin_addr.s_addr == peer.s_addr) {
                sendto(fd, b, (size_t)r, 0, (struct sockaddr *)&a, al);
                last = now_ns();
                count++;
            }
        } else if (p[1].revents) break;
        if (p[0].revents) { // "DONE", or the PC left
            char line[32];
            read_line(c, line, sizeof(line), 500);
            break;
        }
    }
    close(fd);
    reply(c, "{\"echoed\":%u}", count);
}

static bool in_range(int v, int lo, int hi) { return v >= lo && v <= hi; }

static void session(int c, struct in_addr peer) {
    int one = 1;
    setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    set_timeouts(c, 1000);
    ui_log("PC connected");
    char line[128];
    while (!g_stop && read_line(c, line, sizeof(line), 120000)) {
        int a = 0, b = 0, d = 0;
        if (!strcmp(line, "HELLO")) {
            reply(c, "{\"name\":\"nxwlan-probe\",\"version\":\"%s\",\"protocol\":2}", PROBE_VERSION);
        } else if (!strcmp(line, "LINK")) {
            char link[LINK_SIZE];
            report_link_line(link, sizeof(link));
            reply(c, "%s", link);
        } else if (!strcmp(line, "REPORT")) {
            size_t n = 0;
            char *t = report_copy(&n);
            reply(c, "{\"length\":%zu}", n);
            if (t) send_all(c, t, n);
            free(t);
        } else if (sscanf(line, "TCPDOWN %d %d %d", &a, &b, &d) == 3 && in_range(a, 1, MAX_STREAMS) && in_range(b, 2, MAX_SECS)) {
            test_tcp(c, peer, true, a, b, d);
        } else if (sscanf(line, "TCPUP %d %d %d", &a, &b, &d) == 3 && in_range(a, 1, MAX_STREAMS) && in_range(b, 2, MAX_SECS)) {
            test_tcp(c, peer, false, a, b, d);
        } else if (sscanf(line, "UDPDOWN %d %d", &a, &b) == 2 && in_range(a, 1, MAX_SECS)) {
            test_udp_down(c, a, b != 0);
        } else if (sscanf(line, "UDPUP %d", &a) == 1 && in_range(a, 1, MAX_SECS)) {
            test_udp_up(c, peer, a);
        } else if (!strcmp(line, "ECHO")) {
            test_echo(c, peer);
        } else {
            reply(c, "{\"error\":\"unknown command\"}");
        }
    }
    ui_log("PC disconnected");
}

static void net_main(void *arg) {
    (void)arg;
    int l = -1, u = -1;
    bool announced = false;
    while (!g_stop) {
        if (l < 0) l = bind_socket(SOCK_STREAM, CTRL_PORT, 0, 0);
        if (u < 0) u = bind_socket(SOCK_DGRAM, CTRL_PORT, 0, 0);
        if (l < 0 || u < 0) {
            if (!announced) ui_log("Could not open the test port (errno %d), retrying", errno);
            announced = true;
            for (int i = 0; i < 10 && !g_stop; i++) svcSleepThread(100000000ULL);
            continue;
        }
        struct pollfd p[2] = { { .fd = l, .events = POLLIN }, { .fd = u, .events = POLLIN } };
        int r = poll(p, 2, 200);
        if (r < 0 || ((p[0].revents | p[1].revents) & (POLLERR | POLLNVAL))) { // e.g. after sleep
            close(l);
            close(u);
            l = u = -1;
            svcSleepThread(500000000ULL);
            continue;
        }
        struct sockaddr_in a;
        socklen_t al = sizeof(a);
        if (p[1].revents & POLLIN) {
            char b[64];
            ssize_t n = recvfrom(u, b, sizeof(b), 0, (struct sockaddr *)&a, &al);
            if (n == 7 && !memcmp(b, "NXWLAN?", 7)) sendto(u, "NXWLAN!", 7, 0, (struct sockaddr *)&a, al);
        }
        if (p[0].revents & POLLIN) {
            al = sizeof(a);
            int c = accept(l, (struct sockaddr *)&a, &al);
            if (c >= 0) { g_testing = true; session(c, a.sin_addr); close(c); g_testing = false; }
        }
    }
    if (l >= 0) close(l);
    if (u >= 0) close(u);
}

Result net_start(void) {
    Result rc = threadCreate(&s_thread, net_main, NULL, NULL, 0x10000, 0x2B, -2);
    if (R_SUCCEEDED(rc)) {
        rc = threadStart(&s_thread);
        if (R_FAILED(rc)) threadClose(&s_thread);
    }
    s_running = R_SUCCEEDED(rc);
    return rc;
}

void net_stop(void) {
    if (!s_running) return;
    threadWaitForExit(&s_thread);
    threadClose(&s_thread);
    s_running = false;
}
