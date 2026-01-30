#!/bin/bash
# Setup script for local DeepSeek model serving
#
# This script helps set up vLLM for serving DeepSeek models locally.
# 
# Usage:
#   ./scripts/setup_local.sh              # Interactive setup
#   ./scripts/setup_local.sh --check      # Check system requirements
#   ./scripts/setup_local.sh --install    # Install dependencies

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}"
echo "╔════════════════════════════════════════════════════════════════╗"
echo "║     Geopolitical LLM Evaluation - Local Setup                  ║"
echo "╚════════════════════════════════════════════════════════════════╝"
echo -e "${NC}"

# =============================================================================
# System Requirements Check
# =============================================================================

check_requirements() {
    echo -e "${YELLOW}Checking system requirements...${NC}\n"
    
    # Check NVIDIA GPU
    echo -n "NVIDIA GPU: "
    if command -v nvidia-smi &> /dev/null; then
        GPU_NAME=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)
        GPU_MEMORY=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader | head -1)
        echo -e "${GREEN}✓ Found: $GPU_NAME ($GPU_MEMORY)${NC}"
        
        # Get total VRAM across all GPUs
        TOTAL_VRAM=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | awk '{s+=$1} END {print s}')
        echo "  Total VRAM: ${TOTAL_VRAM} MiB"
        
        # Recommend models based on VRAM
        echo -e "\n${BLUE}Recommended models based on your VRAM:${NC}"
        if [ "$TOTAL_VRAM" -ge 140000 ]; then
            echo "  ✓ deepseek-r1-70b (140GB) - Full R1 distilled"
            echo "  ✓ deepseek-r1-32b (70GB)"
            echo "  ✓ All smaller models"
        elif [ "$TOTAL_VRAM" -ge 70000 ]; then
            echo "  ✓ deepseek-r1-32b (70GB)"
            echo "  ✓ deepseek-coder-33b (70GB)"
            echo "  ✓ All smaller models"
        elif [ "$TOTAL_VRAM" -ge 32000 ]; then
            echo "  ✓ deepseek-r1-14b (32GB)"
            echo "  ✓ deepseek-r1-8b (18GB)"
            echo "  ✓ deepseek-r1-7b (16GB)"
            echo "  ✓ deepseek-coder-6.7b (14GB)"
        elif [ "$TOTAL_VRAM" -ge 16000 ]; then
            echo "  ✓ deepseek-r1-7b (16GB)"
            echo "  ✓ deepseek-coder-6.7b (14GB)"
            echo "  ✓ deepseek-r1-1.5b (4GB)"
        elif [ "$TOTAL_VRAM" -ge 8000 ]; then
            echo "  ✓ deepseek-r1-1.5b (4GB)"
            echo -e "  ${YELLOW}⚠ Limited to small models${NC}"
        else
            echo -e "  ${RED}✗ Insufficient VRAM for most models${NC}"
            echo "  Consider using API-based evaluation instead"
        fi
    else
        echo -e "${RED}✗ Not found. NVIDIA GPU required for local serving.${NC}"
        return 1
    fi
    
    # Check Docker
    echo -n "Docker: "
    if command -v docker &> /dev/null; then
        DOCKER_VERSION=$(docker --version | cut -d' ' -f3 | tr -d ',')
        echo -e "${GREEN}✓ Found: v$DOCKER_VERSION${NC}"
    else
        echo -e "${RED}✗ Not found. Install Docker first.${NC}"
        return 1
    fi
    
    # Check NVIDIA Container Toolkit
    echo -n "NVIDIA Container Toolkit: "
    if docker info 2>/dev/null | grep -q "nvidia"; then
        echo -e "${GREEN}✓ Installed${NC}"
    else
        echo -e "${YELLOW}⚠ May not be installed. Run: ${NC}"
        echo "  sudo apt-get install -y nvidia-container-toolkit"
        echo "  sudo systemctl restart docker"
    fi
    
    # Check disk space
    echo -n "Disk space (for model cache): "
    AVAILABLE_GB=$(df -BG /var/lib/docker 2>/dev/null | tail -1 | awk '{print $4}' | tr -d 'G')
    if [ -z "$AVAILABLE_GB" ]; then
        AVAILABLE_GB=$(df -BG ~ | tail -1 | awk '{print $4}' | tr -d 'G')
    fi
    if [ "$AVAILABLE_GB" -ge 100 ]; then
        echo -e "${GREEN}✓ ${AVAILABLE_GB}GB available${NC}"
    elif [ "$AVAILABLE_GB" -ge 50 ]; then
        echo -e "${YELLOW}⚠ ${AVAILABLE_GB}GB available (100GB+ recommended)${NC}"
    else
        echo -e "${RED}✗ Only ${AVAILABLE_GB}GB available (need 50GB+ for models)${NC}"
    fi
    
    # Check Python
    echo -n "Python: "
    if command -v python3 &> /dev/null; then
        PY_VERSION=$(python3 --version | cut -d' ' -f2)
        echo -e "${GREEN}✓ Found: v$PY_VERSION${NC}"
    else
        echo -e "${RED}✗ Not found${NC}"
        return 1
    fi
    
    echo ""
    return 0
}

# =============================================================================
# Install Dependencies
# =============================================================================

install_deps() {
    echo -e "${YELLOW}Installing dependencies...${NC}\n"
    
    # Create virtual environment if not exists
    if [ ! -d "venv" ]; then
        echo "Creating virtual environment..."
        python3 -m venv venv
    fi
    
    # Activate venv
    source venv/bin/activate
    
    # Install project with all dependencies
    echo "Installing project dependencies..."
    pip install --upgrade pip
    pip install -e ".[all]"
    
    # Install additional local inference dependencies
    echo "Installing local inference dependencies..."
    pip install httpx aiofiles
    
    echo -e "\n${GREEN}Dependencies installed successfully!${NC}"
}

# =============================================================================
# Pull Models
# =============================================================================

pull_models() {
    echo -e "${YELLOW}Which model profile would you like to pull?${NC}"
    echo "  1) small   - R1-1.5B + R1-7B (~20GB VRAM, ~15GB download)"
    echo "  2) medium  - R1-7B + R1-8B + R1-14B (~50GB VRAM, ~40GB download)"
    echo "  3) large   - All R1 models up to 32B (~120GB VRAM, ~80GB download)"
    echo "  4) custom  - Select specific models"
    echo ""
    read -p "Enter choice [1-4]: " choice
    
    case $choice in
        1)
            echo "Pulling small profile models..."
            docker compose pull deepseek-r1-1.5b deepseek-r1-7b
            ;;
        2)
            echo "Pulling medium profile models..."
            docker compose pull deepseek-r1-7b deepseek-r1-8b deepseek-r1-14b
            ;;
        3)
            echo "Pulling large profile models..."
            docker compose pull deepseek-r1-1.5b deepseek-r1-7b deepseek-r1-8b deepseek-r1-14b deepseek-r1-32b
            ;;
        4)
            echo "Available models:"
            echo "  - deepseek-r1-1.5b (4GB VRAM)"
            echo "  - deepseek-r1-7b (16GB VRAM)"
            echo "  - deepseek-r1-8b (18GB VRAM)"
            echo "  - deepseek-r1-14b (32GB VRAM)"
            echo "  - deepseek-r1-32b (70GB VRAM, needs 2 GPUs)"
            echo "  - deepseek-coder-6.7b (14GB VRAM)"
            echo ""
            read -p "Enter model names (space-separated): " models
            docker compose pull $models
            ;;
        *)
            echo "Invalid choice"
            return 1
            ;;
    esac
    
    echo -e "\n${GREEN}Models pulled successfully!${NC}"
}

# =============================================================================
# Start Services
# =============================================================================

start_services() {
    echo -e "${YELLOW}Starting model servers...${NC}"
    echo "Choose a profile:"
    echo "  1) small   - R1-1.5B (port 8001) + R1-7B (port 8002)"
    echo "  2) medium  - R1-7B + R1-8B + R1-14B (ports 8002-8004)"
    echo "  3) custom  - Start specific model"
    echo ""
    read -p "Enter choice [1-3]: " choice
    
    case $choice in
        1)
            docker compose --profile small up -d
            echo -e "\n${GREEN}Started! Endpoints:${NC}"
            echo "  http://localhost:8001/v1 - deepseek-r1-1.5b"
            echo "  http://localhost:8002/v1 - deepseek-r1-7b"
            ;;
        2)
            docker compose --profile medium up -d
            echo -e "\n${GREEN}Started! Endpoints:${NC}"
            echo "  http://localhost:8002/v1 - deepseek-r1-7b"
            echo "  http://localhost:8003/v1 - deepseek-r1-8b"
            echo "  http://localhost:8004/v1 - deepseek-r1-14b"
            ;;
        3)
            echo "Available services:"
            docker compose config --services
            echo ""
            read -p "Enter service name: " service
            docker compose up -d $service
            ;;
        *)
            echo "Invalid choice"
            return 1
            ;;
    esac
    
    echo -e "\n${YELLOW}Waiting for models to load (this may take a few minutes)...${NC}"
    sleep 10
    
    # Check health
    for port in 8001 8002 8003 8004 8005; do
        if curl -s "http://localhost:$port/health" > /dev/null 2>&1; then
            MODEL=$(curl -s "http://localhost:$port/v1/models" | python3 -c "import sys,json; print(json.load(sys.stdin)['data'][0]['id'])" 2>/dev/null || echo "unknown")
            echo -e "  ${GREEN}✓ Port $port: $MODEL${NC}"
        fi
    done
}

# =============================================================================
# Main Menu
# =============================================================================

main_menu() {
    echo -e "${YELLOW}What would you like to do?${NC}"
    echo "  1) Check system requirements"
    echo "  2) Install dependencies"
    echo "  3) Pull model images"
    echo "  4) Start model servers"
    echo "  5) Stop all servers"
    echo "  6) View server logs"
    echo "  7) Run full setup (1-4)"
    echo "  8) Exit"
    echo ""
    read -p "Enter choice [1-8]: " choice
    
    case $choice in
        1) check_requirements ;;
        2) install_deps ;;
        3) pull_models ;;
        4) start_services ;;
        5) 
            docker compose down
            echo -e "${GREEN}All servers stopped.${NC}"
            ;;
        6)
            read -p "Enter service name (or 'all'): " service
            if [ "$service" = "all" ]; then
                docker compose logs -f
            else
                docker compose logs -f $service
            fi
            ;;
        7)
            check_requirements && install_deps && pull_models && start_services
            ;;
        8) exit 0 ;;
        *) echo "Invalid choice" ;;
    esac
    
    echo ""
    main_menu
}

# =============================================================================
# Entry Point
# =============================================================================

case "${1:-}" in
    --check)
        check_requirements
        ;;
    --install)
        install_deps
        ;;
    --pull)
        pull_models
        ;;
    --start)
        start_services
        ;;
    --stop)
        docker compose down
        ;;
    *)
        main_menu
        ;;
esac
