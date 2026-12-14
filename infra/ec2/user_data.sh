#!/bin/bash
# EC2 User-Data / Bootstrap Script for Amazon Linux 2023
set -euo pipefail

APP_DIR="/opt/sportsphere"
AWS_REGION="${AWS_REGION:-us-east-1}"

dnf update -y
dnf install -y python3.11 python3.11-pip git nginx

mkdir -p "$APP_DIR"
# Assumes repository is cloned or copied into /opt/sportsphere
cd "$APP_DIR"

python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Provision DynamoDB tables and SNS topic using EC2 Instance Profile credentials
python infra/aws_setup.py --region "$AWS_REGION"

cp infra/ec2/sportsphere.service /etc/systemd/system/sportsphere.service
cp infra/ec2/nginx_sportsphere.conf /etc/nginx/conf.d/sportsphere.conf

systemctl daemon-reload
systemctl enable sportsphere nginx
systemctl restart sportsphere nginx

echo "SportSphere deployed and listening on port 80."
