/* Sends Assetto Corsa shared memory pages over UDP, each behind a 12-byte header.
 *   pace-notes-bridge.exe [HOST [PORT [PHYSICS_MS [QUIET_S]]]]
 * Header: "PNSM", page letter (p, g or s), version 1, length (2 bytes), sequence number (4 bytes), little endian.
 */
#include <winsock2.h>
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct page {
    const char *name;
    char letter;
    DWORD every_ms;
    DWORD max_bytes;
    HANDLE map;
    const unsigned char *view;
    DWORD size;
    DWORD sent_at;
    DWORD tried_at;
    int packet;
};

int main(int argc, char **argv)
{
    const char *host = argc > 1 ? argv[1] : "127.0.0.1";
    int port = argc > 2 ? atoi(argv[2]) : 20778;
    DWORD physics_ms = argc > 3 ? (DWORD)atoi(argv[3]) : 10;
    DWORD quiet_ms = (argc > 4 ? (DWORD)atoi(argv[4]) : 900) * 1000;
    struct page pages[3] = {
        {"Local\\acpmf_physics", 'p', physics_ms, 2048, NULL, NULL, 0, 0, 0, -1},
        {"Local\\acpmf_graphics", 'g', 50, 4096, NULL, NULL, 0, 0, 0, -1},
        {"Local\\acpmf_static", 's', 1000, 4096, NULL, NULL, 0, 0, 0, -1},
    };
    static unsigned char out[12 + 4096];
    struct sockaddr_in to;
    WSADATA wsa;
    SOCKET sock;
    DWORD sequence = 0, changed_at = GetTickCount();

    timeBeginPeriod(1);
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        fprintf(stderr, "bridge: no sockets\n");
        return 2;
    }
    sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    to.sin_port = htons((u_short)port);
    to.sin_addr.s_addr = inet_addr(host);
    if (sock == INVALID_SOCKET || to.sin_addr.s_addr == INADDR_NONE) {
        fprintf(stderr, "bridge: cannot send to %s:%d\n", host, port);
        return 2;
    }
    printf("bridge: sending to %s:%d\n", host, port);
    fflush(stdout);

    for (;;) {
        DWORD now = GetTickCount();
        int i;
        for (i = 0; i < 3; i++) {
            struct page *p = &pages[i];
            int packet;
            if (!p->view) {
                MEMORY_BASIC_INFORMATION info;
                if (now - p->tried_at < 1000 && p->tried_at != 0)
                    continue;
                p->tried_at = now ? now : 1;
                p->map = OpenFileMappingA(FILE_MAP_READ, FALSE, p->name);
                if (!p->map)
                    continue;
                p->view = MapViewOfFile(p->map, FILE_MAP_READ, 0, 0, 0);
                if (!p->view || !VirtualQuery(p->view, &info, sizeof info)) {
                    CloseHandle(p->map);
                    p->view = NULL;
                    continue;
                }
                p->size = info.RegionSize < p->max_bytes ? (DWORD)info.RegionSize : p->max_bytes;
                printf("bridge: %s open, %lu bytes\n", p->name, (unsigned long)p->size);
                fflush(stdout);
            }
            if (now - p->sent_at < p->every_ms)
                continue;
            memcpy(&packet, p->view, sizeof packet);
            if (packet != p->packet)
                changed_at = now;
            else if (p->letter == 'p' && now - p->sent_at < 1000)
                continue;
            p->packet = packet;
            memcpy(out, "PNSM", 4);
            out[4] = (unsigned char)p->letter;
            out[5] = 1;
            out[6] = (unsigned char)(p->size & 0xff);
            out[7] = (unsigned char)(p->size >> 8);
            memcpy(out + 8, &sequence, 4);
            memcpy(out + 12, p->view, p->size);
            sendto(sock, (const char *)out, (int)(12 + p->size), 0, (struct sockaddr *)&to, sizeof to);
            sequence++;
            p->sent_at = now;
        }
        if (quiet_ms && now - changed_at > quiet_ms) {
            printf("bridge: no page changed for %lu s, leaving\n", (unsigned long)(quiet_ms / 1000));
            return 0;
        }
        Sleep(1);
    }
}
