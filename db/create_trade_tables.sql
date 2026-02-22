-- ============================================================
-- AGENT_TRADE 매매 시스템 테이블
-- ============================================================
USE agent_trade;

-- 매매 신호
CREATE TABLE IF NOT EXISTS trade_signals (
    signal_id    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    code         CHAR(6) NOT NULL,
    name         VARCHAR(80) DEFAULT '',
    signal_type  ENUM('BUY','SELL','HOLD') NOT NULL,
    strategy     VARCHAR(40) NOT NULL COMMENT '전략명',
    score        DECIMAL(5,2) DEFAULT 0 COMMENT '신호 강도 0~100',
    reason       TEXT COMMENT '판단 근거',
    target_price INT DEFAULT 0,
    stop_loss    INT DEFAULT 0,
    quantity     INT DEFAULT 0,
    status       ENUM('PENDING','EXECUTED','CANCELLED','EXPIRED') DEFAULT 'PENDING',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    executed_at  TIMESTAMP NULL,
    INDEX idx_sig_agent (agent_id),
    INDEX idx_sig_code (code),
    INDEX idx_sig_status (status),
    INDEX idx_sig_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 매매 내역
CREATE TABLE IF NOT EXISTS trade_history (
    trade_id     BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    signal_id    BIGINT UNSIGNED NULL,
    code         CHAR(6) NOT NULL,
    name         VARCHAR(80) DEFAULT '',
    action       ENUM('BUY','SELL') NOT NULL,
    quantity     INT NOT NULL,
    price        INT NOT NULL,
    total_amount BIGINT NOT NULL,
    fee          INT DEFAULT 0,
    tax          INT DEFAULT 0,
    order_no     VARCHAR(20) DEFAULT '',
    status       ENUM('ORDERED','FILLED','PARTIAL','FAILED','CANCELLED') DEFAULT 'ORDERED',
    filled_qty   INT DEFAULT 0,
    filled_price INT DEFAULT 0,
    pnl          BIGINT DEFAULT 0 COMMENT '실현손익',
    pnl_pct      DECIMAL(7,2) DEFAULT 0 COMMENT '수익률%',
    memo         TEXT,
    ordered_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    filled_at    TIMESTAMP NULL,
    INDEX idx_th_agent (agent_id),
    INDEX idx_th_code (code),
    INDEX idx_th_date (ordered_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 보유 종목 (에이전트별)
CREATE TABLE IF NOT EXISTS agent_holdings (
    holding_id   BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    code         CHAR(6) NOT NULL,
    name         VARCHAR(80) DEFAULT '',
    quantity     INT NOT NULL DEFAULT 0,
    avg_price    INT NOT NULL DEFAULT 0,
    current_price INT DEFAULT 0,
    eval_amount  BIGINT DEFAULT 0,
    pnl          BIGINT DEFAULT 0,
    pnl_pct      DECIMAL(7,2) DEFAULT 0,
    buy_date     DATE NULL,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_hold_agent_code (agent_id, code),
    INDEX idx_hold_agent (agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 에이전트 메모리 (에피소딕)
CREATE TABLE IF NOT EXISTS agent_memory_episodic (
    memory_id    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    code         CHAR(6) DEFAULT '',
    event_type   VARCHAR(40) NOT NULL COMMENT 'BUY/SELL/PROFIT/LOSS/LESSON',
    summary      TEXT NOT NULL,
    score_impact DECIMAL(5,2) DEFAULT 0 COMMENT '교훈 강도',
    trade_id     BIGINT UNSIGNED NULL,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_mem_agent (agent_id),
    INDEX idx_mem_code (code),
    INDEX idx_mem_type (event_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 에이전트 메모리 (시멘틱 - 패턴)
CREATE TABLE IF NOT EXISTS agent_memory_semantic (
    pattern_id   BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    pattern_name VARCHAR(80) NOT NULL,
    description  TEXT,
    hit_count    INT DEFAULT 0,
    accuracy     DECIMAL(5,2) DEFAULT 0,
    last_code    CHAR(6) DEFAULT '',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_sem_agent_pattern (agent_id, pattern_name),
    INDEX idx_sem_agent (agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 일일 스냅샷 (대시보드용)
CREATE TABLE IF NOT EXISTS daily_snapshot (
    snapshot_id  BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    agent_id     INT NOT NULL,
    snap_date    DATE NOT NULL,
    capital      BIGINT DEFAULT 0,
    eval_total   BIGINT DEFAULT 0,
    holding_cnt  INT DEFAULT 0,
    day_pnl      BIGINT DEFAULT 0,
    day_pnl_pct  DECIMAL(7,2) DEFAULT 0,
    cum_pnl      BIGINT DEFAULT 0,
    cum_pnl_pct  DECIMAL(7,2) DEFAULT 0,
    trade_count  INT DEFAULT 0,
    win_count    INT DEFAULT 0,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_snap (agent_id, snap_date),
    INDEX idx_snap_agent (agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
