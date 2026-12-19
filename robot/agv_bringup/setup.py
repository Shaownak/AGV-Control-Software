from glob import glob

from setuptools import find_packages, setup

PACKAGE = "agv_bringup"

setup(
    name=PACKAGE,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{PACKAGE}"]),
        (f"share/{PACKAGE}", ["package.xml", "README.md"]),
        (f"share/{PACKAGE}/launch", glob("launch/*.launch.py")),
        (f"share/{PACKAGE}/urdf", glob("urdf/*.xacro")),
        (f"share/{PACKAGE}/worlds", glob("worlds/*.yaml")),
        (f"share/{PACKAGE}/config", glob("config/*.json5")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="FCS team",
    maintainer_email="fcs@example.invalid",
    description="Bringup for the FCS AGV",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["sim_scan = agv_bringup.sim_scan:main",
                                  "lidar_guard = agv_bringup.lidar_guard_node:main",
                                  "sim_nav_check = agv_bringup.sim_nav_check:main",
                                  "seed_sim = agv_bringup.seed_sim:main"]},
)
