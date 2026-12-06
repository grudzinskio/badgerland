#!/usr/bin/env bash
# Start, stop and check the BadgerLand server (the EC2 instance tagged Name=badgerland).
#
#   scripts/aws-instance.sh status        # state and address
#   scripts/aws-instance.sh start         # start it, then redeploy (the IP changes on start)
#   scripts/aws-instance.sh stop          # stop it: compute stops billing, the disk (~$2.40/month) doesn't
#   scripts/aws-instance.sh ssh           # open a shell on it
#   scripts/aws-instance.sh allow-my-ip   # let your current IP use SSH (e.g. after moving networks)
#
# Needs the AWS CLI, signed in to the account that owns the instance. Region:
# AWS_REGION, default us-east-1.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export AWS_REGION="${AWS_REGION:-us-east-1}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/badgerland_ed25519}"
ssh_opts=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$HOME/.ssh/badgerland_known_hosts")

instance_id() {
  aws ec2 describe-instances \
    --filters Name=tag:Name,Values=badgerland Name=instance-state-name,Values=pending,running,stopping,stopped \
    --query 'Reservations[].Instances[].InstanceId' --output text
}
public_ip() {
  aws ec2 describe-instances --instance-ids "$1" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
}

id="$(instance_id)"
[[ -n "$id" && "$id" != None ]] || { echo "No instance tagged Name=badgerland in $AWS_REGION." >&2; exit 1; }

case "${1:-status}" in
  status)
    aws ec2 describe-instances --instance-ids "$id" \
      --query 'Reservations[0].Instances[0].[InstanceId,InstanceType,State.Name,PublicIpAddress]' --output text
    ip="$(public_ip "$id")"
    [[ "$ip" != None ]] && echo "https://$(echo "$ip" | tr . -).sslip.io"
    ;;
  start)
    aws ec2 start-instances --instance-ids "$id" >/dev/null
    echo "Starting $id..."
    aws ec2 wait instance-status-ok --instance-ids "$id"
    ip="$(public_ip "$id")"
    echo "Running at $ip; redeploying so the site address matches."
    scripts/deploy.sh "ubuntu@$ip"
    ;;
  stop)
    aws ec2 stop-instances --instance-ids "$id" >/dev/null
    echo "Stopping $id. Compute and the public IP stop billing; the disk (about \$2.40/month) doesn't."
    ;;
  ssh)
    exec ssh "${ssh_opts[@]}" "ubuntu@$(public_ip "$id")"
    ;;
  allow-my-ip)
    sg="$(aws ec2 describe-instances --instance-ids "$id" --query 'Reservations[0].Instances[0].SecurityGroups[0].GroupId' --output text)"
    my_ip="$(curl -fsS https://checkip.amazonaws.com)"
    old="$(aws ec2 describe-security-groups --group-ids "$sg" \
      --query 'SecurityGroups[0].IpPermissions[?FromPort==`22`].IpRanges[].CidrIp' --output text)"
    for cidr in $old; do
      aws ec2 revoke-security-group-ingress --group-id "$sg" --protocol tcp --port 22 --cidr "$cidr" >/dev/null
    done
    aws ec2 authorize-security-group-ingress --group-id "$sg" --protocol tcp --port 22 --cidr "$my_ip/32" >/dev/null
    echo "SSH now allowed only from $my_ip."
    ;;
  *)
    sed -n '2,10p' "$0"; exit 2 ;;
esac
