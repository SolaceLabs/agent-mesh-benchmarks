#!/usr/bin/env bash
# Launch the runtime benchmark's server: one dedicated c7g.4xlarge (16 Graviton3 cores) with Ubuntu
# 24.04 arm64 in the default VPC, SSH open only to this machine's public IP, a key pair and security
# group of its own, and a hard power-off after MAX_HOURS that terminates the instance.
#
#   STATE_DIR=~/bench-aws overhead/prod/aws/provision.sh      # prints the instance id and IP
#
# Everything it creates is recorded in STATE_DIR, which teardown.sh reads.
set -euo pipefail
: "${STATE_DIR:?directory for the key and the ids of what this creates}"
name="${NAME:-agent-mesh-benchmarks-runtime}-$(date +%Y%m%d%H%M%S)"
type="${INSTANCE_TYPE:-c7g.4xlarge}"
max_hours="${MAX_HOURS:-6}"
here="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$STATE_DIR"
chmod 700 "$STATE_DIR"

my_ip="$(curl -fsS https://checkip.amazonaws.com | tr -d '[:space:]')"
ami="${AMI:-$(aws ec2 describe-images --owners 099720109477 \
  --filters 'Name=name,Values=ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-arm64-server-*' 'Name=state,Values=available' \
  --query 'sort_by(Images,&CreationDate)[-1].ImageId' --output text)}"
vpc="$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)"
tags="{Key=Name,Value=$name},{Key=project,Value=agent-mesh-benchmarks}"

aws ec2 create-key-pair --key-name "$name" --key-type ed25519 \
  --tag-specifications "ResourceType=key-pair,Tags=[$tags]" --query KeyMaterial --output text > "$STATE_DIR/key.pem"
chmod 600 "$STATE_DIR/key.pem"
echo "$name" > "$STATE_DIR/key-name"

sg="$(aws ec2 create-security-group --group-name "$name" --description "SSH for the agent-mesh-benchmarks runtime run" \
  --vpc-id "$vpc" --tag-specifications "ResourceType=security-group,Tags=[$tags]" --query GroupId --output text)"
echo "$sg" > "$STATE_DIR/security-group"
aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 22 --cidr "$my_ip/32" >/dev/null

sed "s/__MAX_MINUTES__/$((max_hours * 60))/" "$here/user-data.sh" > "$STATE_DIR/user-data.sh"
instance="$(aws ec2 run-instances --image-id "$ami" --instance-type "$type" --key-name "$name" \
  --security-group-ids "$sg" --user-data "file://$STATE_DIR/user-data.sh" \
  --instance-initiated-shutdown-behavior terminate \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=100,VolumeType=gp3,DeleteOnTermination=true}' \
  --tag-specifications "ResourceType=instance,Tags=[$tags]" "ResourceType=volume,Tags=[$tags]" \
  --query 'Instances[0].InstanceId' --output text)"
echo "$instance" > "$STATE_DIR/instance"
aws ec2 wait instance-running --instance-ids "$instance"
ip="$(aws ec2 describe-instances --instance-ids "$instance" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"
echo "$ip" > "$STATE_DIR/ip"
echo "instance $instance at $ip ($type, $ami), powers off after $max_hours h"
