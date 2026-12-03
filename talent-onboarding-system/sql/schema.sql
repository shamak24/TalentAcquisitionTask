-- TalentFlow — Talent Acquisition & Onboarding
-- MySQL 8 schema (generated from the SQLAlchemy models in app/models.py).
-- The app creates these tables automatically on startup, so running this file is optional:
--   mysql -u root -p < sql/schema.sql

CREATE DATABASE IF NOT EXISTS talentflow CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE talentflow;

CREATE TABLE candidates (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	full_name VARCHAR(120) NOT NULL, 
	email VARCHAR(190) NOT NULL, 
	phone VARCHAR(30), 
	location VARCHAR(120), 
	linkedin_url VARCHAR(255), 
	current_company VARCHAR(120), 
	years_experience NUMERIC(4, 1), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE UNIQUE INDEX ix_candidates_email ON candidates (email);

CREATE TABLE departments (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE email_log (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	to_email VARCHAR(190) NOT NULL, 
	subject VARCHAR(255) NOT NULL, 
	body_html TEXT NOT NULL, 
	category VARCHAR(40) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	error VARCHAR(500), 
	attachment_name VARCHAR(255), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_email_log_created_at ON email_log (created_at);

CREATE INDEX ix_email_log_to_email ON email_log (to_email);

CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	full_name VARCHAR(120) NOT NULL, 
	email VARCHAR(190) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	`role` ENUM('admin','recruiter','interviewer') NOT NULL, 
	designation VARCHAR(120), 
	is_active BOOL NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE interviewer_availability (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	interviewer_id INTEGER NOT NULL, 
	start_at DATETIME NOT NULL, 
	end_at DATETIME NOT NULL, 
	is_booked BOOL NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(interviewer_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_interviewer_availability_interviewer_id ON interviewer_availability (interviewer_id);

CREATE INDEX ix_interviewer_availability_start_at ON interviewer_availability (start_at);

CREATE TABLE jobs (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	title VARCHAR(150) NOT NULL, 
	department_id INTEGER, 
	location VARCHAR(120) NOT NULL, 
	employment_type VARCHAR(40) NOT NULL, 
	experience VARCHAR(60), 
	salary_min NUMERIC(12, 2), 
	salary_max NUMERIC(12, 2), 
	openings INTEGER NOT NULL, 
	description TEXT NOT NULL, 
	requirements TEXT, 
	status ENUM('draft','open','closed') NOT NULL, 
	hiring_manager_id INTEGER, 
	created_by_id INTEGER, 
	updated_at DATETIME NOT NULL DEFAULT (now()), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(department_id) REFERENCES departments (id), 
	FOREIGN KEY(hiring_manager_id) REFERENCES users (id), 
	FOREIGN KEY(created_by_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE applications (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	job_id INTEGER NOT NULL, 
	candidate_id INTEGER NOT NULL, 
	stage ENUM('applied','screening','interview','offer','hired','rejected','withdrawn') NOT NULL, 
	resume_path VARCHAR(255), 
	resume_name VARCHAR(255), 
	cover_letter TEXT, 
	source VARCHAR(60) NOT NULL, 
	rating INTEGER, 
	expected_ctc VARCHAR(60), 
	notice_period VARCHAR(60), 
	token VARCHAR(64) NOT NULL, 
	updated_at DATETIME NOT NULL DEFAULT (now()), 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_job_candidate UNIQUE (job_id, candidate_id), 
	FOREIGN KEY(job_id) REFERENCES jobs (id) ON DELETE CASCADE, 
	FOREIGN KEY(candidate_id) REFERENCES candidates (id) ON DELETE CASCADE, 
	UNIQUE (token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_applications_stage ON applications (stage);

CREATE TABLE application_notes (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	author_id INTEGER, 
	body TEXT NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	FOREIGN KEY(author_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE application_stage_history (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	from_stage VARCHAR(20), 
	to_stage VARCHAR(20) NOT NULL, 
	note VARCHAR(255), 
	changed_by_id INTEGER, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	FOREIGN KEY(changed_by_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_application_stage_history_created_at ON application_stage_history (created_at);

CREATE TABLE interviews (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	interviewer_id INTEGER NOT NULL, 
	slot_id INTEGER, 
	round_name VARCHAR(80) NOT NULL, 
	start_at DATETIME NOT NULL, 
	end_at DATETIME NOT NULL, 
	mode ENUM('video','onsite','phone') NOT NULL, 
	location VARCHAR(255), 
	status ENUM('scheduled','completed','cancelled','no_show') NOT NULL, 
	feedback_rating INTEGER, 
	feedback_text TEXT, 
	recommendation VARCHAR(20), 
	reminder_sent BOOL NOT NULL, 
	scheduled_by VARCHAR(20) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	FOREIGN KEY(interviewer_id) REFERENCES users (id), 
	FOREIGN KEY(slot_id) REFERENCES interviewer_availability (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE INDEX ix_interviews_start_at ON interviews (start_at);

CREATE TABLE offers (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	position_title VARCHAR(150) NOT NULL, 
	annual_ctc NUMERIC(12, 2) NOT NULL, 
	currency VARCHAR(5) NOT NULL, 
	joining_bonus NUMERIC(12, 2), 
	joining_date DATE NOT NULL, 
	expiry_date DATE NOT NULL, 
	work_location VARCHAR(120) NOT NULL, 
	reporting_manager VARCHAR(120), 
	probation_months INTEGER NOT NULL, 
	additional_terms TEXT, 
	status ENUM('draft','sent','accepted','declined','withdrawn','expired') NOT NULL, 
	token VARCHAR(64) NOT NULL, 
	pdf_path VARCHAR(255), 
	sent_at DATETIME, 
	viewed_at DATETIME, 
	responded_at DATETIME, 
	signature_name VARCHAR(120), 
	signature_ip VARCHAR(64), 
	decline_reason TEXT, 
	created_by_id INTEGER, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	UNIQUE (token), 
	FOREIGN KEY(created_by_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE onboardings (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	start_date DATE NOT NULL, 
	status ENUM('in_progress','completed') NOT NULL, 
	employee_id VARCHAR(30), 
	token VARCHAR(64) NOT NULL, 
	completed_at DATETIME, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	UNIQUE (application_id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	UNIQUE (token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE scheduling_requests (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	application_id INTEGER NOT NULL, 
	round_name VARCHAR(80) NOT NULL, 
	duration_minutes INTEGER NOT NULL, 
	mode ENUM('video','onsite','phone') NOT NULL, 
	interviewer_ids JSON NOT NULL, 
	token VARCHAR(64) NOT NULL, 
	is_used BOOL NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT (now()), 
	PRIMARY KEY (id), 
	FOREIGN KEY(application_id) REFERENCES applications (id) ON DELETE CASCADE, 
	UNIQUE (token)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE onboarding_tasks (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	onboarding_id INTEGER NOT NULL, 
	title VARCHAR(150) NOT NULL, 
	description VARCHAR(500), 
	category VARCHAR(60) NOT NULL, 
	task_type ENUM('document','form','acknowledge','hr') NOT NULL, 
	form_key VARCHAR(40), 
	status ENUM('pending','submitted','approved','rejected') NOT NULL, 
	document_path VARCHAR(255), 
	document_name VARCHAR(255), 
	form_data JSON, 
	reviewer_comment VARCHAR(500), 
	due_date DATE, 
	sort_order INTEGER NOT NULL, 
	submitted_at DATETIME, 
	completed_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(onboarding_id) REFERENCES onboardings (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
