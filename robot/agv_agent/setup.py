
from setuptools import find_packages, setup

PACKAGE = "agv_agent"

setup(
    name=PACKAGE,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{PACKAGE}"]),
        (f"share/{PACKAGE}", ["package.xml", "README.md"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="FCS team",
    maintainer_email="fcs@example.invalid",
    description="FCS AGV agent: state machine, config store, health, ROS <-> fleet API bridge",
    license="Proprietary",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["agv_agent = agv_agent.node:main"]},
)
