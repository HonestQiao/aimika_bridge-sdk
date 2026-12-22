#!/usr/bin/env python3
"""自动安装 aimika_bridge Skill 所需环境（幂等，可重复执行）。

依次完成：
  1. 克隆 SDK 仓库（GitHub 主源，失败时尝试 Gitee 镜像；目录已存在则复用）
  2. 创建虚拟环境 .venv
  3. pip install -e ".[mcp]"
  4. 获取 aimika_bridge-mcp 绝对路径，合并写入 ~/.workbuddy/mcp.json
  5. 以模拟器模式运行 tools/verify_mcp.py 自检

用法：
    python scripts/install_env.py            # 安装到当前目录的 aimika_bridge-sdk
    python scripts/install_env.py --check    # 只检查，不做任何改动
    python scripts/install_env.py --dir /path/to/aimika_bridge-sdk
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

GITHUB = "https://github.com/HonestQiao/aimika_bridge-sdk.git"
GITEE = "https://gitee.com/honestqiao/aimika_bridge-sdk.git"


def run(cmd, *, cwd=None, env=None, check=True):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, cwd=cwd, env=env, check=check)


def venv_python(sdk: Path) -> Path:
    return sdk / (".venv/Scripts/python.exe" if sys.platform == "win32" else ".venv/bin/python")


def mcp_entry(sdk: Path) -> Path:
    return sdk / (".venv/Scripts/aimika_bridge-mcp.exe" if sys.platform == "win32"
                  else ".venv/bin/aimika_bridge-mcp")


def ensure_sdk(sdk: Path) -> None:
    if (sdk / "pyproject.toml").is_file():
        print(f"SDK 已存在：{sdk}")
        return
    if sdk.exists() and any(sdk.iterdir()):
        raise RuntimeError(f"目录 {sdk} 非空且不是 SDK 仓库，请换 --dir")
    for url in (GITHUB, GITEE):
        try:
            run(["git", "clone", "--depth", "1", url, str(sdk)])
            return
        except subprocess.CalledProcessError:
            print(f"克隆失败，尝试下一个源：{url}", flush=True)
    raise RuntimeError("GitHub 与 Gitee 均克隆失败")


def ensure_venv_and_deps(sdk: Path) -> Path:
    py = venv_python(sdk)
    if not py.is_file():
        run([sys.executable, "-m", "venv", ".venv"], cwd=sdk)
    run([str(py), "-m", "pip", "install", "-e", ".[mcp]"], cwd=sdk)
    entry = mcp_entry(sdk)
    if not entry.is_file():
        raise RuntimeError(f"找不到 MCP 入口：{entry}")
    return entry


def merge_mcp_config(entry: Path, config_path: Path) -> None:
    cfg = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    servers = cfg.setdefault("mcpServers", {})
    servers["aimika_bridge"] = {"command": str(entry)}
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 MCP 配置：{config_path} -> {entry}")


def verify(sdk: Path) -> None:
    env = os.environ.copy()
    env["AIMIKA_BRIDGE_SIM"] = "1"
    run([str(venv_python(sdk)), "tools/verify_mcp.py"], cwd=sdk, env=env)


def main() -> int:
    p = argparse.ArgumentParser(description="自动安装 aimika_bridge Skill 环境")
    p.add_argument("--dir", type=Path, default=Path.cwd() / "aimika_bridge-sdk",
                   help="SDK 仓库目录（默认当前目录下 aimika_bridge-sdk）")
    p.add_argument("--mcp-config", type=Path, default=Path.home() / ".workbuddy/mcp.json",
                   help="WorkBuddy MCP 配置文件")
    p.add_argument("--check", action="store_true", help="只检查，不安装")
    p.add_argument("--no-mcp", action="store_true",
                   help="不写入 MCP 配置（只装 SDK 与 Skill 脚本，适配无 MCP 客户端）")
    args = p.parse_args()

    sdk = args.dir.resolve()
    if args.check:
        py = venv_python(sdk)
        entry = mcp_entry(sdk)
        cfg = json.loads(args.mcp_config.read_text(encoding="utf-8")) if args.mcp_config.is_file() else {}
        print(f"SDK 目录: {sdk} ({'存在' if (sdk / 'pyproject.toml').is_file() else '不存在'})")
        print(f"虚拟环境: {py} ({'存在' if py.is_file() else '不存在'})")
        print(f"MCP 入口: {entry} ({'存在' if entry.is_file() else '不存在'})")
        print(f"MCP 配置: {args.mcp_config} -> {cfg.get('mcpServers', {}).get('aimika_bridge')}")
        return 0

    ensure_sdk(sdk)
    ensure_venv_and_deps(sdk)
    if not args.no_mcp:
        merge_mcp_config(mcp_entry(sdk), args.mcp_config)
    verify(sdk)
    if args.no_mcp:
        print("\n安装完成（未写入 MCP 配置）。板子操作走 skill/scripts/board_cli.py。")
    else:
        print("\n安装完成。若客户端尚未信任该 MCP 服务器，请在连接器管理页点『信任』；"
              "若调用提示工具权限不足，请放行 mcp__aimika_bridge 后重启客户端。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
