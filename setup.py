# SPDX-License-Identifier: GPL-3.0-or-later
from glob import glob

from setuptools import setup

package_name = 'sushruta_hcc'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', glob('launch/*.launch.py')),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Rohit Pujari',
    maintainer_email='20535140+rdpujari@users.noreply.github.com',
    description='Sushruta mission robot for the Healthcare Challenge Hospital Controller',
    license='GPL-3.0-or-later',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'robot = sushruta_hcc.robot_node:main',
            'actors = sushruta_hcc.actors_node:main',
            'referee = sushruta_hcc.referee_node:main',
            'demo = sushruta_hcc.demo_node:main',
            'gz_sync = sushruta_hcc.gz_sync_node:main',
        ],
    },
)
