# PlatformIO post-script: stamps the build identity into project sources only
# (src/), so a new git revision does not force the framework to rebuild.
#
# Defines (all string macros):
#   CROS_GIT_REV            git describe --always --dirty
#   CROS_PLATFORM_VERSION   resolved platformio/teensy version
#   CROS_FRAMEWORK_VERSION  resolved framework-arduinoteensy version
#                           (the Teensy core and bundled Audio library)
#   CROS_TOOLCHAIN_VERSION  resolved toolchain-gccarmnoneeabi-teensy version
import subprocess

Import("env", "projenv")  # noqa: F821  (provided by PlatformIO/SCons)


def git_rev():
    try:
        out = subprocess.check_output(
            ["git", "describe", "--always", "--dirty", "--abbrev=12"],
            cwd=env.subst("$PROJECT_DIR"),
            stderr=subprocess.DEVNULL,
        )
        return out.decode().strip() or "unknown"
    except Exception:
        return "unknown"


def pkg_version(platform, name):
    try:
        return str(platform.get_package_version(name))
    except Exception:
        return "unknown"


platform = env.PioPlatform()
identity = {
    "CROS_GIT_REV": git_rev(),
    "CROS_PLATFORM_VERSION": str(platform.version),
    "CROS_FRAMEWORK_VERSION": pkg_version(platform, "framework-arduinoteensy"),
    "CROS_TOOLCHAIN_VERSION": pkg_version(platform, "toolchain-gccarmnoneeabi-teensy"),
}

projenv.Append(
    CPPDEFINES=[(k, env.StringifyMacro(v)) for k, v in identity.items()]
)
print("CROS build identity: " + ", ".join(f"{k}={v}" for k, v in identity.items()))
