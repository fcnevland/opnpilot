"""Installs the OPNpilot theme into Home Assistant's config folder (opt-in)."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger("opnpilot.theme")

CONFIG = Path("/homeassistant")
THEME_LINE = "themes: !include_dir_merge_named themes"

THEME = """# Installed by the OPNpilot add-on. Safe to edit; it is only rewritten when
# "install_theme" is on and the add-on version changes.
OPNpilot:
  ha-font-family-body: "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
  ha-font-family-heading: "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
  ha-font-family-code: "'JetBrains Mono', ui-monospace, monospace"
  primary-font-family: "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
  paper-font-common-base_-_font-family: "var(--primary-font-family)"
  ha-card-border-radius: "16px"
  ha-card-border-width: "1px"
  ha-card-box-shadow: "none"
  ha-dialog-border-radius: "20px"
  ha-badge-border-radius: "999px"
  mdc-shape-small: "10px"
  mdc-shape-medium: "12px"
  modes:
    dark:
      primary-color: "#7C9CFF"
      accent-color: "#7C9CFF"
      light-primary-color: "#2A3352"
      dark-primary-color: "#5F7FE6"
      text-primary-color: "#0B0D10"
      primary-background-color: "#0B0D10"
      secondary-background-color: "#12161B"
      card-background-color: "#12161B"
      ha-card-background: "#12161B"
      ha-card-border-color: "#232A33"
      ha-dialog-surface-background: "#12161B"
      mdc-theme-surface: "#12161B"
      clear-background-color: "#0B0D10"
      primary-text-color: "#E8ECF1"
      secondary-text-color: "#8A94A3"
      disabled-text-color: "#5B6573"
      divider-color: "#232A33"
      outline-color: "#2B333E"
      app-header-background-color: "#0B0D10"
      app-header-text-color: "#E8ECF1"
      app-header-border-bottom: "1px solid #232A33"
      sidebar-background-color: "#0E1115"
      sidebar-text-color: "#C3CAD4"
      sidebar-icon-color: "#8A94A3"
      sidebar-selected-text-color: "#E8ECF1"
      sidebar-selected-icon-color: "#7C9CFF"
      sidebar-menu-button-text-color: "#E8ECF1"
      state-icon-color: "#A9B2BF"
      paper-item-icon-color: "#A9B2BF"
      success-color: "#5EE6A8"
      warning-color: "#F2B263"
      error-color: "#EF6B6B"
      info-color: "#7C9CFF"
      input-fill-color: "#181D24"
      mdc-text-field-fill-color: "#181D24"
      input-ink-color: "#E8ECF1"
      input-label-ink-color: "#8A94A3"
      input-idle-line-color: "#2B333E"
      code-editor-background-color: "#0B0D10"
      table-row-background-color: "#12161B"
      table-row-alternative-background-color: "#151A20"
      data-table-background-color: "#12161B"
      markdown-code-background-color: "#181D24"
      switch-checked-color: "#7C9CFF"
      switch-checked-button-color: "#7C9CFF"
      switch-checked-track-color: "#3A4A7A"
      switch-unchecked-button-color: "#8A94A3"
      switch-unchecked-track-color: "#2B333E"
      energy-grid-consumption-color: "#7C9CFF"
      energy-solar-color: "#F2B263"
      codemirror-property: "#9DB4FF"
      rgb-primary-color: "124, 156, 255"
      rgb-accent-color: "124, 156, 255"
      rgb-primary-text-color: "232, 236, 241"
      rgb-card-background-color: "18, 22, 27"
    light:
      primary-color: "#4C6FFF"
      accent-color: "#4C6FFF"
      light-primary-color: "#DCE3FF"
      dark-primary-color: "#3A58D6"
      text-primary-color: "#FFFFFF"
      primary-background-color: "#F4F5F7"
      secondary-background-color: "#FFFFFF"
      card-background-color: "#FFFFFF"
      ha-card-background: "#FFFFFF"
      ha-card-border-color: "#E3E6EA"
      ha-dialog-surface-background: "#FFFFFF"
      mdc-theme-surface: "#FFFFFF"
      primary-text-color: "#14181D"
      secondary-text-color: "#5B6573"
      disabled-text-color: "#9AA3AF"
      divider-color: "#E3E6EA"
      outline-color: "#D5DAE0"
      app-header-background-color: "#F4F5F7"
      app-header-text-color: "#14181D"
      app-header-border-bottom: "1px solid #E3E6EA"
      sidebar-background-color: "#FFFFFF"
      sidebar-text-color: "#3B4350"
      sidebar-icon-color: "#5B6573"
      sidebar-selected-text-color: "#14181D"
      sidebar-selected-icon-color: "#4C6FFF"
      state-icon-color: "#5B6573"
      paper-item-icon-color: "#5B6573"
      success-color: "#1F9D63"
      warning-color: "#C97A1A"
      error-color: "#D64545"
      info-color: "#4C6FFF"
      input-fill-color: "#F4F5F7"
      mdc-text-field-fill-color: "#F4F5F7"
      table-row-alternative-background-color: "#F8F9FB"
      switch-checked-color: "#4C6FFF"
      switch-checked-button-color: "#4C6FFF"
      switch-checked-track-color: "#B8C6FF"
      rgb-primary-color: "76, 111, 255"
      rgb-accent-color: "76, 111, 255"
      rgb-primary-text-color: "20, 24, 29"
      rgb-card-background-color: "255, 255, 255"
"""


def install(version: str) -> dict:
    """Write themes/opnpilot.yaml and make sure configuration.yaml loads the themes folder.

    Returns what was done; never raises (logs instead)."""
    result = {"theme_file": False, "configuration_changed": False, "restart_needed": False, "error": None}
    try:
        if not CONFIG.exists():
            result["error"] = "Home Assistant config folder not mapped"
            return result
        themes = CONFIG / "themes"
        themes.mkdir(exist_ok=True)
        target = themes / "opnpilot.yaml"
        marker = themes / ".opnpilot-version"
        if not target.exists() or (marker.read_text().strip() if marker.exists() else "") != version:
            target.write_text(THEME)
            marker.write_text(version)
            result["theme_file"] = True

        cfg = CONFIG / "configuration.yaml"
        text = cfg.read_text() if cfg.exists() else ""
        if "!include_dir_merge_named themes" in text or "!include_dir_named themes" in text:
            return result
        lines = text.splitlines()
        idx = next((i for i, l in enumerate(lines) if l.rstrip() == "frontend:"), None)
        if idx is None and any(l.startswith("frontend:") for l in lines):
            result["error"] = ("configuration.yaml has an unusual 'frontend:' entry; add "
                               f"'{THEME_LINE}' under frontend: yourself")
            return result
        backup = CONFIG / f"configuration.yaml.opnpilot-{int(time.time())}.bak"
        shutil.copy2(cfg, backup) if cfg.exists() else None
        if idx is None:
            lines += ["", "# Added by OPNpilot (themes folder)", "frontend:", f"  {THEME_LINE}"]
        else:
            # Only insert when frontend: has no 'themes:' key yet.
            j = idx + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                if lines[j].strip().startswith("themes:"):
                    result["error"] = ("configuration.yaml already has a frontend themes entry; add "
                                       "the OPNpilot theme file to that folder yourself")
                    return result
                j += 1
            lines.insert(idx + 1, f"  {THEME_LINE}")
        cfg.write_text("\n".join(lines) + "\n")
        result.update({"configuration_changed": True, "restart_needed": True, "backup": backup.name})
        log.info("Added themes folder to configuration.yaml (backup %s); restart Home Assistant once.", backup.name)
    except Exception as err:  # noqa: BLE001
        result["error"] = str(err)
        log.warning("theme install failed: %s", err)
    return result
