#!/bin/sh
# 单机 6 节点 Redis Cluster（3 master + 3 replica，每 master 1 replica）仅本地测试；
# 端口 7001-7006，cluster-node-timeout 3000ms 以便本地快速做故障转移演练。
set -e
for p in 7001 7002 7003 7004 7005 7006; do
  redis-server --port "$p" --cluster-enabled yes \
    --cluster-config-file "/data/nodes-$p.conf" \
    --cluster-node-timeout 3000 --appendonly no --save "" \
    --dir /data --daemonize yes
done
sleep 1
redis-cli --cluster create \
  127.0.0.1:7001 127.0.0.1:7002 127.0.0.1:7003 \
  127.0.0.1:7004 127.0.0.1:7005 127.0.0.1:7006 \
  --cluster-replicas 1 --cluster-yes
tail -f /dev/null
