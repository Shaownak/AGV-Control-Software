from setuptools import find_packages, setup

PACKAGE = "agv_traffic"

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
    description="FCS peer traffic coordination: zone locks, following, overtaking (ROS-free)",
    license="Proprietary",
    tests_require=["pytest"],
)
