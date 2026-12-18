#!/bin/bash

set -e

echo "Starting Open vSwitch..."

mkdir -p /var/run/openvswitch
mkdir -p /var/log/openvswitch
mkdir -p /etc/openvswitch
mkdir -p /dev/net

if [ ! -c /dev/net/tun ]; then
    mknod /dev/net/tun c 10 200
fi

# Create OVS database if it does not exist
if [ ! -f /etc/openvswitch/conf.db ]; then
    ovsdb-tool create \
        /etc/openvswitch/conf.db \
        /usr/share/openvswitch/vswitch.ovsschema
fi

# Start OVS database server
ovsdb-server /etc/openvswitch/conf.db \
    --remote=punix:/var/run/openvswitch/db.sock \
    --pidfile \
    --detach \
    --log-file=/var/log/openvswitch/ovsdb-server.log

# Initialize database
ovs-vsctl --no-wait init

# Start OVS without requiring the kernel module
ovs-vswitchd unix:/var/run/openvswitch/db.sock \
    --pidfile \
    --detach \
    --log-file=/var/log/openvswitch/ovs-vswitchd.log

echo "Open vSwitch started."

ovs-vsctl --timeout=5 show

exec "$@"