#!/usr/bin/env python3
"""
GitOps Database Configuration Manager
"""

import psycopg2
import yaml
import json
import time
from datetime import datetime
from typing import Dict
import logging
import hashlib

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)


class GitOpsConfigManager:
    
    def __init__(self):
        self.conn = None
        self.current_config_hash = None
        
    def connect(self):
        logger.info("Connecting to database...")
        try:
            self.conn = psycopg2.connect(
                host='localhost',
                port=5444,
                dbname='gitops_db',
                user='postgres',
                password='postgres'
            )
            self.conn.autocommit = True
            logger.info("Connected successfully")
            return True
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            return False
    
    def setup_tracking_table(self):
        logger.info("Setting up configuration tracking...")
        
        cursor = self.conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS config_history (
                id SERIAL PRIMARY KEY,
                config_hash VARCHAR(64) UNIQUE,
                config_data TEXT,
                applied_at TIMESTAMP DEFAULT NOW(),
                applied_by VARCHAR(100),
                status VARCHAR(20)
            );
            
            CREATE TABLE IF NOT EXISTS app_config (
                key VARCHAR(100) PRIMARY KEY,
                value TEXT,
                description TEXT,
                updated_at TIMESTAMP DEFAULT NOW()
            );
        """)
        cursor.close()
        logger.info("Tracking tables ready")
    
    def load_config_from_file(self, filepath: str) -> Dict:
        logger.info(f"Loading config from {filepath}...")
        
        with open(filepath, 'r') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded {len(config.get('settings', {}))} settings")
        return config
    
    def calculate_config_hash(self, config: Dict) -> str:
        config_str = json.dumps(config, sort_keys=True)
        return hashlib.sha256(config_str.encode()).hexdigest()
    
    def get_current_config(self) -> Dict:
        cursor = self.conn.cursor()
        cursor.execute("SELECT key, value, description FROM app_config")
        
        current = {}
        for row in cursor.fetchall():
            current[row[0]] = {
                'value': row[1],
                'description': row[2]
            }
        
        cursor.close()
        return current
    
    def apply_config(self, config: Dict) -> bool:
        logger.info("Applying configuration...")
        
        config_hash = self.calculate_config_hash(config)
        cursor = self.conn.cursor()
        
        try:
            settings = config.get('settings', {})
            
            for key, setting in settings.items():
                cursor.execute("""
                    INSERT INTO app_config (key, value, description)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (key) 
                    DO UPDATE SET 
                        value = EXCLUDED.value,
                        description = EXCLUDED.description,
                        updated_at = NOW()
                """, (key, setting['value'], setting.get('description', '')))
                
                logger.info(f"  Applied: {key} = {setting['value']}")
            
            cursor.execute("""
                INSERT INTO config_history (config_hash, config_data, applied_by, status)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (config_hash) DO NOTHING
            """, (config_hash, json.dumps(config), 'gitops-manager', 'applied'))
            
            self.current_config_hash = config_hash
            
            cursor.close()
            logger.info("Configuration applied successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to apply config: {e}")
            cursor.close()
            return False
    
    def validate_config(self, config: Dict) -> tuple:
        logger.info("Validating configuration...")
        
        errors = []
        warnings = []
        
        if 'version' not in config:
            errors.append("Missing 'version' field")
        
        if 'settings' not in config:
            errors.append("Missing 'settings' field")
        
        is_valid = len(errors) == 0
        
        if is_valid:
            logger.info("Configuration is valid")
        else:
            logger.error(f"Configuration has {len(errors)} errors")
        
        return is_valid, errors, warnings
    
    def rollback_to_previous(self) -> bool:
        logger.info("Rolling back to previous configuration...")
        
        cursor = self.conn.cursor()
        
        cursor.execute("""
            SELECT config_hash, config_data
            FROM config_history
            WHERE status = 'applied'
            ORDER BY applied_at DESC
            OFFSET 1
            LIMIT 1
        """)
        
        result = cursor.fetchone()
        
        if not result:
            logger.error("No previous configuration found")
            cursor.close()
            return False
        
        prev_hash, prev_config_str = result
        prev_config = json.loads(prev_config_str)
        
        logger.info(f"Rolling back to config: {prev_hash[:8]}...")
        
        cursor.execute("DELETE FROM app_config")
        
        settings = prev_config.get('settings', {})
        for key, setting in settings.items():
            cursor.execute("""
                INSERT INTO app_config (key, value, description)
                VALUES (%s, %s, %s)
            """, (key, setting['value'], setting.get('description', '')))
        
        cursor.execute("""
            UPDATE config_history
            SET status = 'rolled_back'
            WHERE config_hash = %s
        """, (self.current_config_hash,))
        
        self.current_config_hash = prev_hash
        
        logger.info("Rollback successful")
        cursor.close()
        return True
    
    def show_config_history(self):
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT config_hash, applied_at, applied_by, status
            FROM config_history
            ORDER BY applied_at DESC
            LIMIT 10
        """)
        
        print("\n" + "=" * 80)
        print("CONFIGURATION HISTORY")
        print("=" * 80)
        
        for row in cursor.fetchall():
            config_hash, applied_at, applied_by, status = row
            print(f"\n  Hash: {config_hash[:16]}...")
            print(f"  Applied: {applied_at}")
            print(f"  By: {applied_by}")
            print(f"  Status: {status}")
        
        print("=" * 80)
        cursor.close()
    
    def run_demo(self):
        print("\n" + "=" * 80)
        print("GITOPS DATABASE CONFIGURATION MANAGER")
        print("=" * 80)
        
        if not self.connect():
            return
        
        self.setup_tracking_table()
        
        print("\n" + "=" * 80)
        print("PHASE 1: APPLY INITIAL CONFIGURATION (v1)")
        print("=" * 80)
        
        config_v1 = self.load_config_from_file('configs/database-config-v1.yaml')
        is_valid, errors, warnings = self.validate_config(config_v1)
        
        if not is_valid:
            print(f"Validation failed: {errors}")
            return
        
        self.apply_config(config_v1)
        
        print("\nCurrent Configuration:")
        current = self.get_current_config()
        for key, setting in current.items():
            print(f"  {key}: {setting['value']}")
        
        time.sleep(2)
        
        print("\n" + "=" * 80)
        print("PHASE 2: APPLY UPDATED CONFIGURATION (v2)")
        print("=" * 80)
        
        config_v2 = self.load_config_from_file('configs/database-config-v2.yaml')
        is_valid, errors, warnings = self.validate_config(config_v2)
        
        self.apply_config(config_v2)
        
        print("\nUpdated Configuration:")
        current = self.get_current_config()
        for key, setting in current.items():
            print(f"  {key}: {setting['value']}")
        
        time.sleep(2)
        
        print("\n" + "=" * 80)
        print("PHASE 3: VIEW CONFIGURATION HISTORY")
        print("=" * 80)
        self.show_config_history()
        
        time.sleep(2)
        
        print("\n" + "=" * 80)
        print("PHASE 4: ROLLBACK TO PREVIOUS CONFIGURATION")
        print("=" * 80)
        
        self.rollback_to_previous()
        
        print("\nConfiguration after rollback:")
        current = self.get_current_config()
        for key, setting in current.items():
            print(f"  {key}: {setting['value']}")
        
        self.show_config_history()
        
        print("\n" + "=" * 80)
        print("GITOPS DEMO COMPLETE")
        print("=" * 80)
        print("\nKey Features Demonstrated:")
        print("  - Version-controlled configuration")
        print("  - Validation before apply")
        print("  - Complete change history")
        print("  - Automated rollback capability")
        print("=" * 80)


def main():
    manager = GitOpsConfigManager()
    manager.run_demo()


if __name__ == "__main__":
    main()
