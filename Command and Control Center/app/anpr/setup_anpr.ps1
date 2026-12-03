# Creates the ANPR worker runtime in app\.venv-anpr, separate from the SafeCity venv.
# Downloads from PyPI: fast-plate-ocr 1.1.0, open-image-models 0.6.0, onnxruntime (CPU), opencv-python-headless, numpy.
# On first use the two libraries also download their model files (plate detector and OCR, tens of MB) from GitHub releases.
# Uses the same CPython 3.12 runtime as the SafeCity venv.
$ErrorActionPreference = "Stop"
$py = "D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\runtime\python\cpython-3.12.16-windows-x86_64-none\python.exe"
$venv = "D:\Oc16CCTV\SafeCity-App\app\.venv-anpr"
& $py -m venv $venv
& "$venv\Scripts\python.exe" -m pip install --upgrade pip
& "$venv\Scripts\python.exe" -m pip install "fast-plate-ocr==1.1.0" "open-image-models==0.6.0" onnxruntime opencv-python-headless numpy
& "$venv\Scripts\python.exe" "D:\Oc16CCTV\SafeCity-App\app\anpr\worker.py" --check
