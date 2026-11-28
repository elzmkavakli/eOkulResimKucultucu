"""Build standalone Windows .exe for e-Okul Fotoğraf Küçültme ve Hazırlama Programı."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

import cv2

from make_icon import create_app_icon


def main() -> None:
    app_dir = os.path.dirname(os.path.abspath(__file__))

    parser = argparse.ArgumentParser()
    parser.add_argument("--assets-dir", default=os.path.join(app_dir, "assets"))
    parser.add_argument("--dist-dir", default=app_dir)
    args = parser.parse_args()

    assets_dir = os.path.abspath(args.assets_dir)
    dist_dir = os.path.abspath(args.dist_dir)
    os.makedirs(assets_dir, exist_ok=True)
    os.makedirs(dist_dir, exist_ok=True)

    # 1. Copy source logo and generate circular PNG + .ico
    src_logo_candidates = [
        os.path.join(app_dir, "assets", "images.jpeg"),
        os.path.join(os.path.dirname(app_dir), "images.jpeg"),
    ]
    src_logo = next((p for p in src_logo_candidates if os.path.isfile(p)), None)
    ico_path = os.path.join(assets_dir, "app_icon.ico")
    png_path = os.path.join(assets_dir, "app_icon.png")
    logo_path = os.path.join(assets_dir, "gazimtal_logo.png")
    create_app_icon(ico_path, source_logo=src_logo)
    if src_logo and os.path.abspath(src_logo) != os.path.abspath(os.path.join(assets_dir, "images.jpeg")):
        shutil.copy2(src_logo, os.path.join(assets_dir, "images.jpeg"))

    # 2. Bundle OpenCV frontal face Haar cascade into assets/
    cascade_src = os.path.join(
        cv2.data.haarcascades, "haarcascade_frontalface_default.xml"
    )
    cascade_dst = os.path.join(assets_dir, "haarcascade_frontalface_default.xml")
    shutil.copy2(cascade_src, cascade_dst)
    print("Bundled cascade:", cascade_dst)

    # 3. Build single-file windowed executable using PyInstaller
    work_dir = os.path.join(tempfile.gettempdir(), "eokul_pyinstaller_work")
    spec_dir = os.path.join(tempfile.gettempdir(), "eokul_pyinstaller_spec")

    excludes = [
        "matplotlib",
        "scipy",
        "pandas",
        "tkinter",
        "torch",
        "tensorflow",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "sphinx",
        "PySide6",
        "PyQt6",
        "wx",
        "PIL.ImageQt",
    ]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "eOkulResimKucultucu",
        "--icon",
        ico_path,
        "--distpath",
        dist_dir,
        "--workpath",
        work_dir,
        "--specpath",
        spec_dir,
        "--add-data",
        f"{ico_path};assets",
        "--add-data",
        f"{png_path};assets",
        "--add-data",
        f"{logo_path};assets",
        "--add-data",
        f"{cascade_dst};assets",
    ]
    for mod in excludes:
        cmd.extend(["--exclude-module", mod])
    cmd.append(os.path.join(app_dir, "main.py"))

    print("Running PyInstaller...")
    subprocess.run(cmd, check=True)
    exe_path = os.path.join(dist_dir, "eOkulResimKucultucu.exe")
    print(f"SUCCESS: {exe_path} ({os.path.getsize(exe_path) / (1024*1024):.1f} MB)")


if __name__ == "__main__":
    main()
