#!/bin/sh
# 单机 3 节点 Redis Cluster（3 master, 0 replica）仅供本地测试/验收；数据在 /data。
set -e
for p in 7001 7002 7003; do
  redis-server --port "$p" --cluster-enabled yes \
    --cluster-config-file "/data/nodes-$p.conf" \
    --cluster-node-timeout 5000 --appendonly no --save "" \
    --dir /data --daemonize yes
done
sleep 1
redis-cli --cluster create 127.0.0.1:7001 127.0.0.1:7002 127.0.0.1:7003 \
  --cluster-replicas 0 --cluster-yes
tail -f /dev/null
