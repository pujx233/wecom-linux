FROM ubuntu@sha256:8feb4d8ca5354def3d8fce243717141ce31e2c428701f6682bd2fafe15388214 AS build
COPY sdk /sdk
COPY archives /archives
RUN /sdk/install-deps && /sdk/finish && /sdk/build-python && rm -rf /sdk /archives

FROM scratch
COPY --from=build / /
ENV PATH=/opt/wecom-sdk/python/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
WORKDIR /work
CMD ["/bin/bash"]
