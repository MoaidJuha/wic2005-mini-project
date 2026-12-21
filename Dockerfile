FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    mininet \
    openvswitch-switch \
    frr \
    frr-pythontools \
    nftables \
    ethtool \
    python3 \
    python3-pip \
    python3-venv \
    python3-flask \
    python3-prometheus-client \
    python3-requests \
    python3-yaml \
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
    libyang2-tools \
    python3-yaml \
    python3-pytest \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

COPY entrypoint.sh /usr/local/bin/entrypoint.sh

RUN chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

CMD ["/bin/bash"]
