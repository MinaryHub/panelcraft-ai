-- Database written by version 0.8.0 (demo data, one edited project). Used by UpgradeTest.
BEGIN TRANSACTION;
CREATE TABLE app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );
INSERT INTO "app_settings" VALUES('llm_config','{"provider":"ollama","base_url":"http://localhost:11434","model":"llama3","api_key":"k","temperature":0.1,"timeout_sec":25}');
CREATE TABLE audit_logs (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                action TEXT NOT NULL,
                actor TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
INSERT INTO "audit_logs" VALUES('AUD-C7CAABD3','TENANT-KBAT','PRJ-BAT01','PROJECT_SAVED','Guest Admin (demo)','Updated ''Edited in 0.8'' (2 loads, LS Electric/Mitsubishi Electric)','2026-12-24T22:09:49');
INSERT INTO "audit_logs" VALUES('AUD-60D65456','TENANT-KBAT','PRJ-BAT01','LAYOUT_MOVED','Guest Admin (demo)','Updated 2D positions for -Q0','2026-12-24T22:09:49');
INSERT INTO "audit_logs" VALUES('AUD-553D4C22','TENANT-KBAT','MACRO_LIB','EPLAN_MACRO_SAVED','Guest Admin (demo)','Saved .ema macro KB-1 -> X.ema (Var A)','2026-12-24T22:09:49');
INSERT INTO "audit_logs" VALUES('AUD-1D2A073F','TENANT-KBAT','CATALOG','CATALOG_IMPORTED','Guest Admin (demo)','Uploaded 5 company parts from ''c.csv''','2026-12-24T22:09:49');
INSERT INTO "audit_logs" VALUES('AUD-FB580E86','TENANT-KBAT','PRJ-BAT01','REVISION_CREATED','Guest Admin (demo)','Created Rev.A (Draft)','2026-12-24T22:09:49');
CREATE TABLE custom_catalog (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
                category TEXT NOT NULL,
                manufacturer TEXT NOT NULL,
                part_number TEXT NOT NULL,
                rated_value REAL NOT NULL,
                spec TEXT NOT NULL,
                unit_price_krw INTEGER NOT NULL,
                lead_time_days INTEGER NOT NULL,
                lifecycle_status TEXT NOT NULL
            );
INSERT INTO "custom_catalog" VALUES('TENANT-KBAT-CUST-MCCB-ABS50cCUST30A','TENANT-KBAT','MCCB','LS Electric','ABS50c-CUST-30A',30.0,'사내표준 MCCB 3P 50AF/30AT',49000,2,'Preferred (사내표준)');
INSERT INTO "custom_catalog" VALUES('TENANT-KBAT-CUST-MC-MC18bSTD24V','TENANT-KBAT','MC','LS Electric','MC-18b-STD-24V',18.0,'사내표준 전자접촉기 18A DC24V',26500,1,'Preferred (사내표준)');
INSERT INTO "custom_catalog" VALUES('TENANT-KBAT-CUST-INVERTER-LSLV0015G100STD','TENANT-KBAT','INVERTER','LS Electric','LSLV0015G100-STD',1.5,'사내표준 인버터 3P 380V 1.5kW',295000,3,'Preferred (사내표준)');
INSERT INTO "custom_catalog" VALUES('TENANT-KBAT-CUST-SERVO-MRJ570GSTD','TENANT-KBAT','SERVO','Mitsubishi Electric','MR-J5-70G-STD',0.75,'사내표준 서보 드라이브 750W',590000,5,'Preferred (사내표준)');
INSERT INTO "custom_catalog" VALUES('TENANT-KBAT-CUST-SMPS-NDR24024STD','TENANT-KBAT','SMPS','MeanWell','NDR-240-24-STD',10.0,'사내표준 SMPS DC24V 10A',61000,2,'Preferred (사내표준)');
CREATE TABLE custom_macros (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
                macro_code TEXT NOT NULL,
                eplan_file TEXT NOT NULL,
                variant TEXT NOT NULL DEFAULT 'A',
                representation_type TEXT NOT NULL DEFAULT 'Multi-line',
                target_load_type TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                placeholder_vars_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "custom_macros" VALUES('KB-1','TENANT-KBAT','KB-1','X.ema','A','Multi-line','motor_inv','Own macro','','{}','2026-12-24T22:09:49');
CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
                name TEXT NOT NULL,
                client TEXT NOT NULL,
                data_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "projects" VALUES('PRJ-BAT01','TENANT-KBAT','Edited in 0.8','K-Battery Tech (Plant 2)','{"id":"PRJ-BAT01","tenant_id":"TENANT-KBAT","name":"Edited in 0.8","client":"K-Battery Tech (Plant 2)","description":"4x 1.5kW VFD conveyors, 2x 750W lift servos, 12x pneumatic clamps, 18x sensors, PLd redundant E-Stop","settings":{"standard_profile":"IEC 60204-1","power_system":"3P_380V_60Hz","control_voltage_dc":24,"preferred_vendor":"LS Electric","plc_vendor":"Mitsubishi Electric","io_spare_ratio":0.2,"ambient_temp_c":35.0,"max_internal_temp_c":45.0,"supply_transformer_kva":500.0,"supply_impedance_pct":4.5,"feeder_length_m":25.0,"enclosure_install_type":"freestanding_all_open"},"loads":[{"id":"l1","tag":"CONV_MAIN","name":"Main Conveyor VFD Motor","load_type":"motor_inv","power_kw":1.5,"quantity":4,"voltage":380,"phases":3,"cable_length_m":22.0,"power_factor":0.85,"efficiency":0.88,"demand_factor":0.85,"safety_level":null,"has_surge_suppressor":true,"has_emi_filter":true,"notes":""},{"id":"l2","tag":"LIFT_SRV","name":"Vertical Lift AC Servo Axis","load_type":"servo","power_kw":0.75,"quantity":2,"voltage":220,"phases":1,"cable_length_m":15.0,"power_factor":0.85,"efficiency":0.88,"demand_factor":0.85,"safety_level":null,"has_surge_suppressor":true,"has_emi_filter":true,"notes":""}],"layout_overrides":{"-Q0":{"x_mm":200.0,"y_mm":90.0}},"updated_at":"2026-12-24T22:09:49"}','2026-12-24T22:09:49');
CREATE TABLE revisions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version_tag TEXT NOT NULL,
                status TEXT NOT NULL,
                author TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL,
                bom_total_krw INTEGER NOT NULL,
                total_io_points INTEGER NOT NULL,
                error_count INTEGER NOT NULL,
                snapshot_json TEXT NOT NULL
            );
INSERT INTO "revisions" VALUES('REV-D64C3A84','PRJ-BAT01','Rev.A','Draft','Old','','2026-12-24T22:09:49',7643550,38,3,'{"settings": {"standard_profile": "IEC 60204-1", "power_system": "3P_380V_60Hz", "control_voltage_dc": 24, "preferred_vendor": "LS Electric", "plc_vendor": "Mitsubishi Electric", "io_spare_ratio": 0.2, "ambient_temp_c": 35.0, "max_internal_temp_c": 45.0, "supply_transformer_kva": 500.0, "supply_impedance_pct": 4.5, "feeder_length_m": 25.0, "enclosure_install_type": "freestanding_all_open"}, "loads": [{"id": "l1", "tag": "CONV_MAIN", "name": "Main Conveyor VFD Motor", "load_type": "motor_inv", "power_kw": 1.5, "quantity": 4, "voltage": 380, "phases": 3, "cable_length_m": 22.0, "power_factor": 0.85, "efficiency": 0.88, "demand_factor": 0.85, "safety_level": null, "has_surge_suppressor": true, "has_emi_filter": true, "notes": ""}, {"id": "l2", "tag": "LIFT_SRV", "name": "Vertical Lift AC Servo Axis", "load_type": "servo", "power_kw": 0.75, "quantity": 2, "voltage": 220, "phases": 1, "cable_length_m": 15.0, "power_factor": 0.85, "efficiency": 0.88, "demand_factor": 0.85, "safety_level": null, "has_surge_suppressor": true, "has_emi_filter": true, "notes": ""}], "layout_overrides": {"-Q0": {"x_mm": 200.0, "y_mm": 90.0}}, "bom": [{"line_no": 1, "category": "주 차단기 (Main MCCB)", "iec_tags": ["-Q0"], "manufacturer": "LS Electric", "part_number": "ABS50c-CUST-30A", "spec": "주전원 사내표준 MCCB 3P 50AF/30AT", "quantity": 1, "unit": "EA", "unit_price_krw": 49000, "total_price_krw": 49000, "lead_time_days": 2, "lifecycle_status": "Preferred (사내표준)"}, {"line_no": 2, "category": "강압 변압기 (Transformer)", "iec_tags": ["-T1"], "manufacturer": "Hanyoung Nux", "part_number": "HY-TR-3KVA", "spec": "Dry Step-Down Transformer 380/480V→220V 3.0kVA", "quantity": 1, "unit": "EA", "unit_price_krw": 285000, "total_price_krw": 285000, "lead_time_days": 5, "lifecycle_status": "Active"}, {"line_no": 3, "category": "서지 보호기 (SPD)", "iec_tags": ["-F0"], "manufacturer": "Phoenix Contact", "part_number": "VAL-MS 320/3+1", "spec": "Type 2 3상 서지 보호기 (40kA)", "quantity": 1, "unit": "EA", "unit_price_krw": 165000, "total_price_krw": 165000, "lead_time_days": 4, "lifecycle_status": "Active"}, {"line_no": 4, "category": "차단기 (MCCB)", "iec_tags": ["-Q1..Q4", "-Q5..Q6"], "manufacturer": "LS Electric", "part_number": "ABS50c-CUST-30A", "spec": "사내표준 MCCB 3P 50AF/30AT", "quantity": 6, "unit": "EA", "unit_price_krw": 49000, "total_price_krw": 294000, "lead_time_days": 2, "lifecycle_status": "Preferred (사내표준)"}, {"line_no": 5, "category": "인버터 (VFD)", "iec_tags": ["-U1..U4"], "manufacturer": "LS Electric", "part_number": "LSLV0015G100-STD", "spec": "사내표준 인버터 3P 380V 1.5kW", "quantity": 4, "unit": "EA", "unit_price_krw": 295000, "total_price_krw": 1180000, "lead_time_days": 3, "lifecycle_status": "Preferred (사내표준)"}, {"line_no": 6, "category": "서보 드라이브", "iec_tags": ["-U5..U6"], "manufacturer": "Mitsubishi Electric", "part_number": "MR-J5-70G-STD", "spec": "사내표준 서보 드라이브 750W", "quantity": 2, "unit": "EA", "unit_price_krw": 590000, "total_price_krw": 1180000, "lead_time_days": 5, "lifecycle_status": "Preferred (사내표준)"}, {"line_no": 7, "category": "노이즈 필터 (EMI)", "iec_tags": ["-Z5"], "manufacturer": "Schaffner", "part_number": "FN3258-7A", "spec": "3상 인버터 입력 EMI 필터", "quantity": 4, "unit": "EA", "unit_price_krw": 85000, "total_price_krw": 340000, "lead_time_days": 5, "lifecycle_status": "Active"}, {"line_no": 8, "category": "SMPS (DC24V)", "iec_tags": ["-G1"], "manufacturer": "MeanWell", "part_number": "NDR-240-24-STD", "spec": "사내표준 SMPS DC24V 10A", "quantity": 1, "unit": "EA", "unit_price_krw": 61000, "total_price_krw": 61000, "lead_time_days": 2, "lifecycle_status": "Preferred (사내표준)"}, {"line_no": 9, "category": "PLC (AO)", "iec_tags": ["-A1.4", "-A1.5"], "manufacturer": "Mitsubishi Electric", "part_number": "R60DA4", "spec": "4ch Analog Output (4-20mA/0-10V)", "quantity": 2, "unit": "EA", "unit_price_krw": 430000, "total_price_krw": 860000, "lead_time_days": 7, "lifecycle_status": "Active"}, {"line_no": 10, "category": "PLC (CPU)", "iec_tags": ["-A1.1"], "manufacturer": "Mitsubishi Electric", "part_number": "R04CPU", "spec": "MELSEC iQ-R CPU 40K Step", "quantity": 1, "unit": "EA", "unit_price_krw": 920000, "total_price_krw": 920000, "lead_time_days": 7, "lifecycle_status": "Active"}, {"line_no": 11, "category": "PLC (DI)", "iec_tags": ["-A1.2"], "manufacturer": "Mitsubishi Electric", "part_number": "RX41C4", "spec": "DC24V 32pt Digital Input (Sink/Source)", "quantity": 1, "unit": "EA", "unit_price_krw": 265000, "total_price_krw": 265000, "lead_time_days": 5, "lifecycle_status": "Active"}, {"line_no": 12, "category": "PLC (DO)", "iec_tags": ["-A1.3"], "manufacturer": "Mitsubishi Electric", "part_number": "RY41NT2P", "spec": "Transistor 32pt Digital Output (Sink)", "quantity": 1, "unit": "EA", "unit_price_krw": 295000, "total_price_krw": 295000, "lead_time_days": 5, "lifecycle_status": "Active"}, {"line_no": 13, "category": "PLC (PSU)", "iec_tags": ["-A1.0"], "manufacturer": "Mitsubishi Electric", "part_number": "R61P", "spec": "MELSEC iQ-R Power Supply AC100-240V", "quantity": 1, "unit": "EA", "unit_price_krw": 210000, "total_price_krw": 210000, "lead_time_days": 5, "lifecycle_status": "Active"}, {"line_no": 14, "category": "냉각 팬", "iec_tags": ["-M_FAN1"], "manufacturer": "Rittal", "part_number": "SK 3240.100", "spec": "TopTherm 필터팬 180 m³/h + 배기필터", "quantity": 1, "unit": "EA", "unit_price_krw": 185000, "total_price_krw": 185000, "lead_time_days": 4, "lifecycle_status": "Active"}, {"line_no": 15, "category": "단자대 (Terminal Block)", "iec_tags": ["-X1, -X2"], "manufacturer": "Phoenix Contact", "part_number": "UT 4 / PT 2.5 MIX", "spec": "동력/제어 배선 단자대 + 엔드브라켓", "quantity": 20, "unit": "EA", "unit_price_krw": 1800, "total_price_krw": 36000, "lead_time_days": 2, "lifecycle_status": "Active"}, {"line_no": 16, "category": "제어반 외함", "iec_tags": ["=A1+P1"], "manufacturer": "Rittal", "part_number": "Rittal VX 8085.000", "spec": "IP55 분체도장 외함 1000 × 1800 × 500 mm (자립형 1면)", "quantity": 1, "unit": "EA", "unit_price_krw": 1280000, "total_price_krw": 1280000, "lead_time_days": 7, "lifecycle_status": "Active"}, {"line_no": 17, "category": "판넬 내부 배선 (Panel Wire)", "iec_tags": ["-W_INT"], "manufacturer": "LS Cable / KIV", "part_number": "KIV-0.75SQ", "spec": "HIV 0.75 SQ (18 AWG) — Control / PLC I/O (DC24V), DC24V Bus Distribution, Drive Output (Drive→-X1), Power Feeder (MCCB→Drive) (128 routes, duct-routed)", "quantity": 90, "unit": "M", "unit_price_krw": 380, "total_price_krw": 34200, "lead_time_days": 2, "lifecycle_status": "Auto-Routed"}, {"line_no": 18, "category": "판넬 내부 배선 (Panel Wire)", "iec_tags": ["-W_INT"], "manufacturer": "LS Cable / KIV", "part_number": "KIV-4.0SQ", "spec": "HIV 4.0 SQ (12 AWG) — Main Bus Distribution (6 routes, duct-routed)", "quantity": 3, "unit": "M", "unit_price_krw": 1450, "total_price_krw": 4350, "lead_time_days": 2, "lifecycle_status": "Auto-Routed"}]}');
CREATE TABLE tenants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                industry TEXT NOT NULL,
                titleblock_company TEXT NOT NULL,
                default_standard TEXT NOT NULL,
                default_vendor TEXT NOT NULL,
                default_plc TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
INSERT INTO "tenants" VALUES('TENANT-KBAT','K-Battery Automation','EV Battery & FA Equipment OEM','K-BATTERY AUTOMATION CO., LTD.','IEC 60204-1','LS Electric','Mitsubishi Electric','2026-12-24T22:09:49');
INSERT INTO "tenants" VALUES('TENANT-HSEMI','H-Semicon Systems','Semiconductor Wet Process OEM','H-SEMICON SYSTEMS INC.','IEC 60204-1','Schneider Electric','Siemens','2026-12-24T22:09:49');
INSERT INTO "tenants" VALUES('TENANT-USLOG','Apex Robotics & Logistics','Global Smart Logistics & Robotics (UL 508A)','APEX ROBOTICS & LOGISTICS LLC','UL 508A','ABB','Rockwell Automation','2026-12-24T22:09:49');
CREATE TABLE users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
INSERT INTO "users" VALUES('USR-4B47FFC0','admin@panelcraft.ai','pbkdf2_sha256$8a356d09e9a07629267685fd494e3020$170e8c798662ff76fdf5ea8a8bcddc491c074fcfdf27f7b5731bede9773f1160','Alex Kim (Admin)','admin','TENANT-KBAT','2026-12-24T22:09:49');
INSERT INTO "users" VALUES('USR-F5201F2C','reviewer@panelcraft.ai','pbkdf2_sha256$ab8ca198012d94198628913d0221ea62$4040f9f78afc779487117589e68c1532fd48dc41ae4fe75faf094582f07ba3bd','Sarah Park (Lead Reviewer)','reviewer','TENANT-KBAT','2026-12-24T22:09:49');
INSERT INTO "users" VALUES('USR-9F1D380A','designer@panelcraft.ai','pbkdf2_sha256$dfdb2af6e21fa0ca6b15f5454ee72d42$6c924c5df50949c7d2a76c86100432f3e847934ae2d34ce056ab71ff6e863e87','J. Lee (Control Designer)','designer','TENANT-KBAT','2026-12-24T22:09:49');
INSERT INTO "users" VALUES('USR-AB575C73','viewer@panelcraft.ai','pbkdf2_sha256$ff0c9a46e4b99726cca41bef453aeca9$4a22c9f3316b51bf6170c5e92a08eb5e5f9db1f7427d145414456b43a659b042','M. Choi (Client Viewer)','viewer','TENANT-KBAT','2026-12-24T22:09:49');
COMMIT;
