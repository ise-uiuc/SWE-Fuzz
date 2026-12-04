/* CLI-entry developer-test coverage (F-15; "run through the product
 * CLI; unit tests excluded").
 *
 * LD_PRELOADed into every process of a developer test suite run (swefuzz/coverage/scorer.py, conf cli_bins). At load time a
 * process compares its own executable (stat of /proc/self/exe: device and inode, so hard links such as git's dashed
 * builtins are the same program) with the product CLI binaries in $SWEFUZZ_CLI_BINS (':'-separated paths).
 * A CLI process, and every process a CLI process starts (marked by $SWEFUZZ_CLI_DESC, which it inherits), sets
 * GCOV_PREFIX to $SWEFUZZ_CLI_GCOV (GCOV_PREFIX_STRIP=0), so its counters go to a separate tree. This is what an
 * agent's test is counted with: the program started at its CLI and whatever that runs. Every other process (a unit
 * test program, a library test driver, the test runner itself) unsets GCOV_PREFIX and writes the build's own .gcda
 * files. libgcov reads GCOV_PREFIX when it writes the counters (at exit), after this constructor.
 * $SWEFUZZ_CLI_LOG, when set: one line per process, "cli|desc|other <exe>" (O_APPEND, one write each).
 *
 * Staying loaded: a test harness may replace LD_PRELOAD or clear the environment for the programs it starts (git's
 * test-lib.sh sets LD_PRELOAD=libc_malloc_debug.so.0 around every test). So execve, execv, execvp, execvpe, execl,
 * execlp, execle, posix_spawn and posix_spawnp are wrapped: the child's environment gets this library back in
 * LD_PRELOAD (appended) and the SWEFUZZ_CLI_* values this process started with, when they are missing. The
 * wrappers run between fork and exec, so they use the stack only (no malloc).
 * Limits: a statically linked program, or one that execs by raw syscall, never loads this: it writes the build's
 * .gcda and counts as non-CLI; a child that keeps GCOV_PREFIX but runs without this shim counts as CLI.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <limits.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

extern char **environ;

#define VAR_MAX 8192
static const char *const NAMES[] = {"SWEFUZZ_CLI_BINS=", "SWEFUZZ_CLI_GCOV=", "SWEFUZZ_CLI_LOG=",
                                    "SWEFUZZ_CLI_DESC="};
#define NVARS 4
static char saved[NVARS][VAR_MAX]; /* "NAME=value" as this process started (DESC only when it is CLI or desc) */
static char self[PATH_MAX];        /* this library's path, for LD_PRELOAD */
static int active;
typedef int (*execve_t)(const char *, char *const[], char *const[]);
typedef int (*spawn_t)(pid_t *, const char *, const posix_spawn_file_actions_t *, const posix_spawnattr_t *,
                       char *const[], char *const[]);
static execve_t r_execve, r_execvpe;
static spawn_t r_spawn, r_spawnp;

static int is_cli(const struct stat *me, const char *bins) {
  char path[PATH_MAX];
  for (const char *p = bins; *p;) {
    const char *e = strchr(p, ':');
    size_t n = e ? (size_t)(e - p) : strlen(p);
    struct stat st;
    if (n > 0 && n < sizeof path) {
      memcpy(path, p, n);
      path[n] = 0;
      if (stat(path, &st) == 0 && st.st_dev == me->st_dev && st.st_ino == me->st_ino)
        return 1;
    }
    if (!e)
      break;
    p = e + 1;
  }
  return 0;
}

static void save(int i, const char *value) {
  if (value && strlen(NAMES[i]) + strlen(value) < VAR_MAX)
    snprintf(saved[i], VAR_MAX, "%s%s", NAMES[i], value);
}

__attribute__((constructor)) static void cli_gcov_init(void) {
  r_execve = (execve_t)dlsym(RTLD_NEXT, "execve");
  r_execvpe = (execve_t)dlsym(RTLD_NEXT, "execvpe");
  r_spawn = (spawn_t)dlsym(RTLD_NEXT, "posix_spawn");
  r_spawnp = (spawn_t)dlsym(RTLD_NEXT, "posix_spawnp");
  const char *bins = getenv("SWEFUZZ_CLI_BINS"), *dir = getenv("SWEFUZZ_CLI_GCOV");
  if (!bins || !dir)
    return;
  Dl_info info;
  if (dladdr((void *)cli_gcov_init, &info) && info.dli_fname && strlen(info.dli_fname) < sizeof self)
    strcpy(self, info.dli_fname);
  save(0, bins);
  save(1, dir);
  save(2, getenv("SWEFUZZ_CLI_LOG"));
  active = saved[0][0] && saved[1][0];
  struct stat me;
  int cli = stat("/proc/self/exe", &me) == 0 && is_cli(&me, bins);
  int desc = !cli && getenv("SWEFUZZ_CLI_DESC") != NULL;
  if (cli || desc) {
    setenv("GCOV_PREFIX", dir, 1);
    setenv("GCOV_PREFIX_STRIP", "0", 1);
    setenv("SWEFUZZ_CLI_DESC", "1", 1);
    save(3, "1");
  } else {
    unsetenv("GCOV_PREFIX");
    unsetenv("GCOV_PREFIX_STRIP");
  }
  const char *log = getenv("SWEFUZZ_CLI_LOG");
  if (!log)
    return;
  char exe[PATH_MAX], line[PATH_MAX + 16];
  ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
  exe[n > 0 ? n : 0] = 0;
  int len = snprintf(line, sizeof line, "%s %s\n", cli ? "cli" : desc ? "desc" : "other", exe);
  if (len <= 0)
    return;
  if ((size_t)len >= sizeof line)
    len = sizeof line - 1;
  int fd = open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
  if (fd >= 0) {
    (void)!write(fd, line, (size_t)len);
    close(fd);
  }
}

/* --- keeping the shim and its values across exec (stack only) --- */

static size_t env_count(char *const envp[]) {
  size_t n = 0;
  while (envp && envp[n])
    n++;
  return n;
}

static const char *env_find(char *const envp[], const char *name_eq) {
  size_t k = strlen(name_eq);
  for (size_t i = 0; envp && envp[i]; i++)
    if (strncmp(envp[i], name_eq, k) == 0)
      return envp[i];
  return NULL;
}

static int has_token(const char *list, const char *tok) {
  size_t k = strlen(tok);
  for (const char *p = list; (p = strstr(p, tok)) != NULL; p += k)
    if ((p == list || p[-1] == ' ' || p[-1] == ':') && (p[k] == 0 || p[k] == ' ' || p[k] == ':'))
      return 1;
  return 0;
}

/* Size of the LD_PRELOAD entry the child needs (0: envp is fine as it is). */
static size_t ld_size(char *const envp[]) {
  if (!active || !self[0])
    return 0;
  const char *ld = env_find(envp, "LD_PRELOAD=");
  if (ld && has_token(ld + 11, self))
    return 0;
  return (ld ? strlen(ld) : 11) + strlen(self) + 2;
}

/* out (count + NVARS + 2 slots) gets envp with LD_PRELOAD fixed into ldbuf and the missing saved values. */
static char *const *env_fix(char *const envp[], char **out, char *ldbuf, size_t ldsz) {
  if (!active)
    return envp;
  size_t n = 0;
  int need = 0;
  for (int i = 0; i < NVARS; i++)
    if (saved[i][0] && !env_find(envp, NAMES[i]))
      need = 1;
  if (!ldsz && !need)
    return envp;
  const char *ld = env_find(envp, "LD_PRELOAD=");
  for (size_t i = 0; envp && envp[i]; i++)
    if (!(ldsz && envp[i] == ld))
      out[n++] = envp[i];
  if (ldsz) {
    if (ld && ld[11])
      snprintf(ldbuf, ldsz, "%s %s", ld, self);
    else
      snprintf(ldbuf, ldsz, "LD_PRELOAD=%s", self);
    out[n++] = ldbuf;
  }
  for (int i = 0; i < NVARS; i++)
    if (saved[i][0] && !env_find(envp, NAMES[i]))
      out[n++] = saved[i];
  out[n] = NULL;
  return out;
}

#define FIXED(envp, fixed)                                                                                           \
  size_t ldsz_ = ld_size(envp);                                                                                      \
  char ldbuf_[ldsz_ ? ldsz_ : 1];                                                                                     \
  char *out_[env_count(envp) + NVARS + 2];                                                                           \
  char *const *fixed = env_fix(envp, out_, ldbuf_, ldsz_)

/* the real functions are looked up in the constructor (dlsym between fork and exec could block); this is only for a
 * call made before it ran */
#define REAL(var, name)                                                                                              \
  if (!(var))                                                                                                        \
  (var) = (typeof(var))dlsym(RTLD_NEXT, name)

int execve(const char *path, char *const argv[], char *const envp[]) {
  FIXED(envp, env);
  REAL(r_execve, "execve");
  return r_execve(path, argv, env);
}

int execvpe(const char *file, char *const argv[], char *const envp[]) {
  FIXED(envp, env);
  REAL(r_execvpe, "execvpe");
  return r_execvpe(file, argv, env);
}

int execv(const char *path, char *const argv[]) { return execve(path, argv, environ); }

int execvp(const char *file, char *const argv[]) { return execvpe(file, argv, environ); }

/* execl, execlp, execle: the arguments into an argv on the stack */
#define ARGV_FROM_VA(arg, argv)                                                                                      \
  size_t argc_ = 1;                                                                                                  \
  va_list ap_;                                                                                                       \
  va_start(ap_, arg);                                                                                                \
  while (va_arg(ap_, char *))                                                                                        \
    argc_++;                                                                                                         \
  va_end(ap_);                                                                                                       \
  char *argv[argc_ + 1];                                                                                             \
  argv[0] = (char *)arg;                                                                                             \
  va_start(ap_, arg);                                                                                                \
  for (size_t i_ = 1; i_ <= argc_; i_++)                                                                             \
    argv[i_] = va_arg(ap_, char *);

int execl(const char *path, const char *arg, ...) {
  ARGV_FROM_VA(arg, argv)
  va_end(ap_);
  return execve(path, argv, environ);
}

int execlp(const char *file, const char *arg, ...) {
  ARGV_FROM_VA(arg, argv)
  va_end(ap_);
  return execvpe(file, argv, environ);
}

int execle(const char *path, const char *arg, ...) {
  ARGV_FROM_VA(arg, argv)
  char *const *envp = va_arg(ap_, char *const *);
  va_end(ap_);
  return execve(path, argv, envp);
}

int posix_spawn(pid_t *pid, const char *path, const posix_spawn_file_actions_t *fa, const posix_spawnattr_t *at,
                char *const argv[], char *const envp[]) {
  FIXED(envp, env);
  REAL(r_spawn, "posix_spawn");
  return r_spawn(pid, path, fa, at, argv, env);
}

int posix_spawnp(pid_t *pid, const char *file, const posix_spawn_file_actions_t *fa, const posix_spawnattr_t *at,
                 char *const argv[], char *const envp[]) {
  FIXED(envp, env);
  REAL(r_spawnp, "posix_spawnp");
  return r_spawnp(pid, file, fa, at, argv, env);
}
