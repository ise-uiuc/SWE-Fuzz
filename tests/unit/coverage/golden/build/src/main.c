#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int classify(int x);
int shout(const char *s);
static int never(int a) { return a > 3 ? a * 2 : a - 1; }          /* no call: every arm missed */
static int sum(const int *v, int n) {
  int t = 0;
  for (int i = 0; i < n; i++)
    if (v[i] > 0 && v[i] % 2 == 0) t += v[i];
    else if (v[i] < 0 || v[i] == 7) t -= 1;
  return t;
}
int main(int argc, char **argv) {
  int v[] = {1, 2, -3, 4, 7};
  int n = argc > 1 ? atoi(argv[1]) : 5;
  if (n > 5) n = 5;
  switch (n) {
    case 0: puts("none"); break;
    case 5: printf("%d\n", sum(v, n)); break;
    default: printf("part %d\n", sum(v, n));
  }
  if (argc > 7) return never(argc);   /* LCOV_EXCL_LINE */
  printf("%d %d\n", classify(n), shout(argc > 2 ? argv[2] : "hi"));
  return 0;
}
