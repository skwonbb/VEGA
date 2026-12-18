# RQ5 edge benchmark image: Node 20 + snarkjs 0.7.6 + rapidsnark (native prover).
FROM node:20-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential cmake libgmp-dev libsodium-dev nasm m4 git time \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/bench
RUN npm init -y >/dev/null && npm install snarkjs@0.7.6 >/dev/null
ARG RAPIDSNARK_REF=main
RUN git clone --recursive https://github.com/iden3/rapidsnark.git /opt/rapidsnark \
    && cd /opt/rapidsnark && git checkout ${RAPIDSNARK_REF} && git submodule update --init --recursive \
    && git rev-parse HEAD > /opt/rapidsnark.commit \
    && ./build_gmp.sh aarch64 \
    && make host_arm64 \
    && ln -s "$(find /opt/rapidsnark -path '*bin/prover' -type f | head -1)" /usr/local/bin/rapidsnark && rapidsnark 2>&1 | head -1
COPY prove_snarkjs.js run_reps.sh /opt/bench/
ENTRYPOINT ["bash", "/opt/bench/run_reps.sh"]
