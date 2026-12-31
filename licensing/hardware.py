"""A stable id for this computer, read from the hardware each time so it cannot be copied as a file."""
import hashlib
import platform
import re
import subprocess


def _hardware_uuid() -> str:
    if platform.system() == "Darwin":
        output = subprocess.check_output(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], text=True, timeout=10)
        return re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', output).group(1)
    if platform.system() == "Windows":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return str(winreg.QueryValueEx(key, "MachineGuid")[0])
    with open("/etc/machine-id", encoding="ascii") as file:
        return file.read().strip()


def get_machine_id() -> str:
    code = hashlib.sha256(f"LABUUHCARGO:{_hardware_uuid()}".encode()).hexdigest().upper()
    return f"LBC-PC-{code[:4]}-{code[4:8]}"
