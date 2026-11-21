#!/usr/bin/env bash
# Remove everything provision.sh created: the instance, then its security group and key pair, then
# the local key. Safe to run twice.
#
#   STATE_DIR=~/bench-aws overhead/prod/aws/teardown.sh
set -uo pipefail
: "${STATE_DIR:?directory provision.sh wrote}"
if [ -f "$STATE_DIR/instance" ]; then
  instance="$(cat "$STATE_DIR/instance")"
  aws ec2 terminate-instances --instance-ids "$instance" >/dev/null 2>&1
  aws ec2 wait instance-terminated --instance-ids "$instance" && echo "terminated $instance"
fi
[ -f "$STATE_DIR/security-group" ] && aws ec2 delete-security-group --group-id "$(cat "$STATE_DIR/security-group")" \
  && echo "deleted security group"
[ -f "$STATE_DIR/key-name" ] && aws ec2 delete-key-pair --key-name "$(cat "$STATE_DIR/key-name")" && echo "deleted key pair"
rm -f "$STATE_DIR/key.pem"
