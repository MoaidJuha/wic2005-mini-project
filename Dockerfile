FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    mininet \
    openvswitch-switch \
    frr \
    frr-pythontools \
    python3 \
    python3-pip \
    python3-venv \
    iproute2 \
    iputils-ping \
    traceroute \
    tcpdump \
    iperf3 \
    kmod \
    git \
    curl \
    nano \
    nftables \
    ethtool \
    curl \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

CMD ["/bin/bash"]

WORKDIR /workspace

COPY entrypoint.sh /usr/local/bin/entrypoint.sh

RUN chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

CMD ["/bin/bash"]