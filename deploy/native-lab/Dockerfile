# Disposable test image only. Never install this on the running PBX.
FROM voicebot-linux-playout:py31214
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential pkg-config libedit-dev libjansson-dev libsqlite3-dev uuid-dev libxml2-dev libssl-dev curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp/build
RUN curl --fail --location https://downloads.asterisk.org/pub/telephony/asterisk/old-releases/asterisk-18.10.0.tar.gz -o asterisk.tar.gz \
    && echo '6bf59b8ef05c3c245c36d3e1916e843891d6af716e951a1c32453fc16e70eb12  asterisk.tar.gz' | sha256sum -c - \
    && sha256sum asterisk.tar.gz > /usr/local/share/asterisk-source.sha256 \
    && tar -xzf asterisk.tar.gz && cd asterisk-18.10.0 \
    && ./configure --without-pjproject --without-dahdi --without-pri \
    && make menuselect.makeopts \
    && menuselect/menuselect --disable BUILD_NATIVE --disable-category MENUSELECT_CORE_SOUNDS --disable-category MENUSELECT_MOH --disable-category MENUSELECT_EXTRA_SOUNDS menuselect.makeopts \
    && make -j2 && make install && rm -rf /tmp/build
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
