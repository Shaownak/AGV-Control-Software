from glob import glob

from setuptools import find_packages, setup

PACKAGE = "agv_base_driver"

setup(
    name=PACKAGE,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{PACKAGE}"]),
        (f"share/{PACKAGE}", ["package.xml", "README.md"]),
        (f"share/{PACKAGE}/config", glob("config/*.yaml")),
        (f"share/{PACKAGE}/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="FCS team",
    maintainer_email="fcs@example.invalid",
    description="Swerve base driver for the FCS AGV",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": [f"base_driver = {PACKAGE}.node:main"]},
)
