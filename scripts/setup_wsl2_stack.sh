#!/usr/bin/env bash
# ==============================================================================
# JE-180 Turbojet — Turnkey WSL2 Ubuntu 22.04 / 24.04 Open-Source CFD/FEA Stack
# Installs: Gmsh, OpenFOAM (ESI v2312/v2406), SU2 (v8 MPI), CalculiX (ccx),
#           and Python 3.11 venv (CadQuery/OCP, ROSS, Cantera, ParaBlade deps).
#
# Run INSIDE WSL2 Ubuntu after `wsl --install -d Ubuntu` on Windows:
#   cd /mnt/c/Users/Kamira/Documents/Coding_project/jet_engine
#   bash scripts/setup_wsl2_stack.sh
# ==============================================================================
set -euo pipefail

echo "=== [1/5] Updating apt & installing core build/MPI/Gmsh/CalculiX packages ==="
sudo apt-get update
sudo apt-get install -y \
  build-essential cmake git curl wget ca-certificates gnupg \
  openmpi-bin libopenmpi-dev \
  gmsh calculix-ccx \
  python3.11 python3.11-venv python3.11-dev python3-pip \
  libgl1-mesa-glx libxrender1 libxt6

echo "=== [2/5] Installing OpenFOAM (ESI official Ubuntu repository) ==="
if ! command -v simpleFoam >/dev/null 2>&1; then
  curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash
  sudo apt-get update
  sudo apt-get install -y openfoam2406-default || sudo apt-get install -y openfoam2312-default
  OF_BASHRC=$(ls /usr/lib/openfoam/openfoam*/etc/bashrc | tail -n 1)
  if ! grep -q "openfoam.*etc/bashrc" ~/.bashrc; then
    echo "source ${OF_BASHRC}" >> ~/.bashrc
  fi
  echo "OpenFOAM installed: ${OF_BASHRC}"
else
  echo "OpenFOAM already installed."
fi

echo "=== [3/5] Installing SU2 (pre-built Linux64 MPI binary) ==="
SU2_DIR="${HOME}/opt/SU2"
if [ ! -x "${SU2_DIR}/bin/SU2_CFD" ]; then
  mkdir -p "${SU2_DIR}"
  SU2_VER="v8.1.0"
  SU2_URL="https://github.com/su2code/SU2/releases/download/${SU2_VER}/SU2-${SU2_VER}-linux64-mpi.zip"
  echo "Downloading ${SU2_URL} ..."
  curl -L -o /tmp/su2.zip "${SU2_URL}"
  sudo apt-get install -y unzip
  unzip -o /tmp/su2.zip -d "${SU2_DIR}"
  rm -f /tmp/su2.zip
  if ! grep -q "opt/SU2/bin" ~/.bashrc; then
    echo "export SU2_HOME=${SU2_DIR}" >> ~/.bashrc
    echo 'export PATH=$SU2_HOME/bin:$PATH' >> ~/.bashrc
    echo 'export PYTHONPATH=$SU2_HOME/bin:$PYTHONPATH' >> ~/.bashrc
  fi
else
  echo "SU2 already present in ${SU2_DIR}."
fi

echo "=== [4/5] Creating isolated Python 3.11 venv (CadQuery/OCP, ROSS, Cantera) ==="
VENV_DIR="${HOME}/.venvs/je180-cfd"
if [ ! -d "${VENV_DIR}" ]; then
  python3.11 -m venv "${VENV_DIR}"
fi
source "${VENV_DIR}/bin/activate"
pip install --upgrade pip wheel
pip install numpy scipy pyyaml matplotlib meshio trimesh cantera ross-rotordynamics cadquery

echo "=== [5/5] Verifying JE-180 Toolchain & CadQuery STEP BRepCheck ==="
echo "  gmsh     : $(gmsh --version 2>&1 | head -n 1)"
echo "  ccx      : $(ccx -v 2>&1 | head -n 1 || true)"
echo "  SU2_CFD  : $(${SU2_DIR}/bin/SU2_CFD --version 2>&1 | head -n 1 || true)"
python -c "import cadquery as cq, ross, cantera; print('  Python3.11 OK: CadQuery, ROSS, Cantera imported cleanly!')"

echo ""
echo "=== NEXT STEPS (JE-180 Phase 4 High-Fidelity Sign-Off) ==="
echo "1. Open a fresh WSL2 shell (or run: source ~/.bashrc && source ~/.venvs/je180-cfd/bin/activate)"
echo "2. Run OpenCascade STEP BRepCheck:  python cad/cadquery/build_je180_assembly.py"
echo "3. Run ROSS Step 4.5 rotordynamics: python fea/ross/run_je180_ross.py"
echo "4. Run CalculiX Step 4.4 cyclic FEA: cd fea/calculix && ccx impeller_cyclic && ccx turbine_rotor_cyclic"
echo "5. Mesh & run SU2 Step 4.1/4.3 CFD: mpirun -n 8 SU2_CFD cfd/su2/compressor_rans.cfg"
echo "6. Validate all gates deterministically: python cfd/validate_solver_contracts.py"
