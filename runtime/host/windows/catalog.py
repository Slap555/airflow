from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

import yaml

from runtime import lang


@dataclass(frozen=True)
class AppSpec:
    name: str
    executable: Path
    window_image: Path
    windows_apps: Path
    window_class: str | None = None
    package: str | None = None
    hosted_package: str | None = None

    def accepts(self, image: Path, window_class: str, hosted_image: Path | None) -> bool:
        """Match the exact installed app and its hosted provider, if any."""
        direct = str(image).casefold() == str(self.window_image).casefold()
        packaged = self.package is not None and self._package_image(image, self.package)
        if self.window_class and self.window_class != window_class and not packaged:
            return False
        if not (direct or packaged):
            return False

        if self.hosted_package is None:
            return hosted_image is None

        return (packaged and hosted_image is None or
                direct and hosted_image is not None and self._package_image(hosted_image, self.hosted_package))

    def _package_image(self, image: Path, package: str) -> bool:
        try:
            relative = image.relative_to(self.windows_apps)
        except ValueError:
            return False

        expected_image = "CalculatorApp.exe" if package == "Microsoft.WindowsCalculator" else "Notepad.exe"
        return (len(relative.parts) == 2 and relative.parts[0].casefold().startswith(package.casefold() + "_")
                and relative.name.casefold() == expected_image.casefold())


def fold_name(name: str) -> str:
    """Normalize a spoken alias without accepting approximate names."""
    normalized = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", plain))


ALIASES = {
    "calculadora": "calculator", "calculator": "calculator",
    "bloc de notas": "notepad", "notepad": "notepad",
    "edge": "edge", "microsoft edge": "edge",
    "explorador": "explorer", "explorador de archivos": "explorer", "file explorer": "explorer",
}


def named_in_speech(name: str, speech: str) -> bool:
    """Require an explicitly spoken alias for the same closed-catalogue app."""
    key = ALIASES.get(fold_name(name))
    if key is None:
        return False

    words = " " + fold_name(speech) + " "
    if any(" " + alias + " " in words for alias, target in ALIASES.items() if target == key):
        return True

    return any(ALIASES.get(fold_name(spoken_open(speech, locale) or "")) == key for locale in ("es", "en"))


def spoken_open(speech: str, language: str) -> str | None:
    """Recognize only a full, explicit opening request in the local language pack."""
    if language not in ("en", "es"):
        return None
    with (Path(lang.ROOT) / "data" / "windows_open.yaml").open(encoding="utf-8") as stream:
        translations = yaml.safe_load(stream)

    normalized = fold_name(speech)
    for locale in (language, "es" if language == "en" else "en"):
        for alias, phrases in translations[locale].items():
            if any(normalized == fold_name(phrase) for phrase in phrases):
                return alias
    return None


def known_apps(system: Path, windows: Path, program_files: Path, program_files_x86: Path) -> dict[str, AppSpec]:
    """Build the closed catalogue from trusted installation directories."""
    packages = program_files / "WindowsApps"
    edge_root = program_files_x86 if (program_files_x86 / "Microsoft" / "Edge" / "Application" /
                                      "msedge.exe").is_file() else program_files
    edge = edge_root / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    return {
        "calculator": AppSpec("calculator", system / "calc.exe", system / "ApplicationFrameHost.exe",
                              packages, "ApplicationFrameWindow", package="Microsoft.WindowsCalculator",
                              hosted_package="Microsoft.WindowsCalculator"),
        "notepad": AppSpec("notepad", system / "notepad.exe", system / "notepad.exe",
                           packages, package="Microsoft.WindowsNotepad"),
        "edge": AppSpec("edge", edge, edge, packages),
        "explorer": AppSpec("explorer", windows / "explorer.exe", windows / "explorer.exe",
                            packages, "CabinetWClass"),
    }
