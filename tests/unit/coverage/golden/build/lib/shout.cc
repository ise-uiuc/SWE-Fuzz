#include <cstring>
#include <stdexcept>
#include <string>
template <typename T> static int pick(T a, T b) {        // instantiated twice: one arm set per line (F-01)
  if (a < b) return 1;
  return a == b ? 0 : -1;
}
static int check(const char *s) {
  if (!s) throw std::invalid_argument("null");           // a throw: its exception arms leave the report (F-02)
  return (int)std::strlen(s);
}
extern "C" int shout(const char *s) {
  int n = 0;
  try {
    n = check(s) + pick<int>(1, 2) + pick<double>(2.0, 1.0);
    std::string t(s);
    if (t.size() > 3) n += 10;
  } catch (const std::exception &) {
    n = -100;
  }
  return n;
}
