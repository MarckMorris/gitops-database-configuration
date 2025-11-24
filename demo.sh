#!/bin/bash
echo "Starting GitOps Database Configuration Manager..."
docker-compose up -d
sleep 10
pip install pyyaml
python src/gitops_manager.py
