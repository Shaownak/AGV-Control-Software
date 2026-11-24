# Developer setup on Windows 10/11

The PC parts (backend, Tauri app, `fake_agv`, `fleet_api`, firmware) build and run **natively on Windows**.
Everything under `robot/` (ROS 2 Jazzy, Gazebo) builds and runs **inside Docker Desktop** (or WSL2 Ubuntu 24.04).
**Do not install ROS on Windows.**

## 1. Native tools (winget, PowerShell)

```powershell
winget install --id Git.Git -e --scope user
winget install --id Python.Python.3.12 -e --scope user
winget install --id OpenJS.NodeJS.LTS -e
winget install --id Rustlang.Rustup -e
winget install --id Microsoft.VisualStudio.2022.BuildTools -e --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
winget install --id BrechtSanders.WinLibs.POSIX.UCRT -e --scope user   # host g++ for firmware native tests
```

Open a new terminal afterwards so `PATH` picks up the tools, then run `.\scripts\setup.ps1` — it creates
`.venv` and installs the Python packages plus PlatformIO and clang-format into it. WebView2 ships with
Windows 11.

## 2. Docker Desktop (for `robot/`)

1. Check virtualization is on: Task Manager → Performance → CPU → "Virtualization: Enabled".
2. In an **administrator** PowerShell, enable WSL2 (Docker's backend) and reboot when asked:
   ```powershell
   wsl --install --no-distribution
   ```
3. Install Docker Desktop (admin rights needed):
   ```powershell
   winget install --id Docker.DockerDesktop -e
   ```
   or download the installer from docker.com → Products → Docker Desktop → Windows (AMD64).
   In the installer keep **"Use WSL 2 instead of Hyper-V"** ticked.
4. Make sure your account is in the local `docker-users` group (a silent/winget install may leave it
   empty; check with `net localgroup docker-users`). If not, in an **administrator** PowerShell:
   ```powershell
   net localgroup docker-users "<DOMAIN>\<user>" /add
   ```
   Then **reboot** (enables WSL2 and the virtual machine platform), start Docker Desktop and accept its terms.
5. Docker Desktop → Settings → Resources: give it at least 6 GB RAM and 4 CPUs (Gazebo needs more: 8 GB).
6. Verify in a normal PowerShell:
   ```powershell
   docker version
   docker run --rm hello-world
   docker buildx ls
   ```
7. For arm64 Pi images, QEMU emulation is included in Docker Desktop; `docker buildx ls` should list
   `linux/arm64` under the default builder.

## 3. Alternative: WSL2 Ubuntu 24.04 instead of Docker

```powershell
wsl --install -d Ubuntu-24.04
```
Then inside Ubuntu, follow the ROS 2 Jazzy apt install guide and build `robot/` with `colcon`.
The Docker route is preferred because it matches CI and the Pi image.
