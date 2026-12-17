/* Test helper: publishes three changing pages under Assetto Corsa's shared memory names.
 *   shm-writer.exe [SECONDS]
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    const char *names[3] = {"Local\\acpmf_physics", "Local\\acpmf_graphics", "Local\\acpmf_static"};
    const DWORD sizes[3] = {800, 1580, 820};
    unsigned char *views[3];
    int seconds = argc > 1 ? atoi(argv[1]) : 5, i, step;

    for (i = 0; i < 3; i++) {
        HANDLE map = CreateFileMappingA(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, sizes[i], names[i]);
        views[i] = map ? MapViewOfFile(map, FILE_MAP_WRITE, 0, 0, 0) : NULL;
        if (!views[i]) {
            fprintf(stderr, "writer: cannot publish %s\n", names[i]);
            return 2;
        }
        memset(views[i], 0, sizes[i]);
    }
    memcpy(views[2] + 4, "writer", 6);
    printf("writer: publishing for %d s\n", seconds);
    fflush(stdout);
    for (step = 1; step <= seconds * 100; step++) {
        float speed = (float)(step % 200);
        memcpy(views[0], &step, sizeof step);
        memcpy(views[0] + 28, &speed, sizeof speed);
        if (step % 5 == 0) {
            int packet = step / 5;
            memcpy(views[1], &packet, sizeof packet);
        }
        Sleep(10);
    }
    return 0;
}
