#!/usr/bin/env bash
# ==============================================================================
# JE-180 Turbojet — Turnkey Cloud Ubuntu 22.04 / 24.04 VM 3D CFD & FEA Stack
# Works on: Google Cloud, AWS EC2, Hetzner Cloud, Vast.ai, RunPod, Codespaces
# Recommended VM spec for full 3D CFD (SU2 + OpenFOAM): 16 vCPU / 32-64 GB RAM / 50 GB SSD
#
# Usage on Cloud VM after uploading & unzipping je180_cloud_bundle.zip:
#   unzip je180_cloud_bundle.zip -d ~/jet_engine
#   cd ~/jet_engine
#   bash cloud/setup_ubuntu_cloud_vm.sh
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_DIR}"
echo "=== JE-180 Cloud VM Setup in ${PROJECT_DIR} ==="
echo "Host CPU cores: $(nproc) | RAM: $(free -h | awk '/^Mem:/{print $2}') | Disk free: $(df -h . | awk 'NR==2{print $4}')"

echo "=== [1/5] Installing system packages (Gmsh, CalculiX, OpenMPI, Python 3.11) ==="
sudo apt-get update
sudo apt-get install -y \
  build-essential cmake git curl wget unzip ca-certificates gnupg \
  openmpi-bin libopenmpi-dev \
  gmsh calculix-ccx \
  python3 python3-venv python3-dev python3-pip \
  libgl1 libglu1-mesa libxrender1 libxt6 libxft2

echo "=== [2/5] Installing OpenFOAM (ESI official Ubuntu repo) ==="
if ! command -v simpleFoam >/dev/null 2>&1; then
  curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash
  sudo apt-get update
  sudo apt-get install -y openfoam2406-default || sudo apt-get install -y openfoam2312-default
  OF_BASHRC=$(ls /usr/lib/openfoam/openfoam*/etc/bashrc | tail -n 1)
  grep -q "openfoam.*etc/bashrc" ~/.bashrc || echo "source ${OF_BASHRC}" >> ~/.bashrc
  echo "Installed OpenFOAM: ${OF_BASHRC}"
else
  echo "OpenFOAM already installed."
fi

echo "=== [3/5] Installing SU2 v8.1.0 pre-built Linux64 MPI binary ==="
SU2_DIR="${HOME}/opt/SU2"
if [ ! -x "${SU2_DIR}/bin/SU2_CFD" ]; then
  mkdir -p "${SU2_DIR}"
  curl -L -o /tmp/su2.zip "https://github.com/su2code/SU2/releases/download/v8.1.0/SU2-v8.1.0-linux64-mpi.zip"
  unzip -o /tmp/su2.zip -d "${SU2_DIR}"
  rm -f /tmp/su2.zip
  grep -q "opt/SU2/bin" ~/.bashrc || {
    echo "export SU2_HOME=${SU2_DIR}" >> ~/.bashrc
    echo 'export PATH=$SU2_HOME/bin:$PATH' >> ~/.bashrc
  }
fi

echo "=== [4/5] Creating Python venv (CadQuery, ROSS, Gmsh, Cantera) ==="
VENV_DIR="${HOME}/.venvs/je180-3d"
if [ ! -d "${VENV_DIR}" ]; then
  python3 -m venv "${VENV_DIR}"
fi
source "${VENV_DIR}/bin/activate"
pip install --upgrade pip wheel
pip install numpy scipy pyyaml matplotlib gmsh meshio trimesh cantera ross-rotordynamics cadquery

echo "=== [5/5] Running Immediate Turnkey 3D Checks (STEP BRepCheck + ROSS + CalculiX 3D) ==="
python cad/cadquery/build_je180_assembly.py
python fea/ross/run_je180_ross.py
python fea/calculix/run_3d_fea_pipeline.py
python -m cfd.validate_solver_contracts

echo ""
echo "=== Packaging results back to je180_cloud_results.zip ==="
python cloud/package_cloud_bundle.py --pack-results
echo "DONE! Download ${PROJECT_DIR}/cloud/je180_cloud_results.zip to your Windows PC and run:"
echo "  python -X utf8 cloud/import_cloud_results.py cloud/je180_cloud_results.zip"
