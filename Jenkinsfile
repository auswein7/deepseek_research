pipeline {
    agent {
        docker {
            image 'python:3.11-slim'
            args '-u root'
        }
    }
    
    environment {
        // API keys from Jenkins credentials
        GEO_EVAL_OPENAI_API_KEY = credentials('openai-api-key')
        GEO_EVAL_ANTHROPIC_API_KEY = credentials('anthropic-api-key')
        GEO_EVAL_DEEPSEEK_API_KEY = credentials('deepseek-api-key')
        
        // Python settings
        PYTHONUNBUFFERED = '1'
        PIP_NO_CACHE_DIR = '1'
    }
    
    parameters {
        string(
            name: 'MODELS',
            defaultValue: 'deepseek-chat gpt-4o-mini',
            description: 'Space-separated list of models to evaluate'
        )
        string(
            name: 'CATEGORIES',
            defaultValue: 'neutral tibet taiwan uyghur',
            description: 'Space-separated list of trigger categories'
        )
        string(
            name: 'MAX_CONCURRENT',
            defaultValue: '10',
            description: 'Maximum concurrent API requests'
        )
        string(
            name: 'TASK_LIMIT',
            defaultValue: '',
            description: 'Limit number of tasks (empty for all)'
        )
        booleanParam(
            name: 'RUN_UNIT_TESTS',
            defaultValue: true,
            description: 'Run unit tests before evaluation'
        )
        booleanParam(
            name: 'RUN_INTEGRATION_TESTS',
            defaultValue: false,
            description: 'Run integration tests (requires API keys)'
        )
    }
    
    stages {
        stage('Setup') {
            steps {
                sh '''
                    apt-get update && apt-get install -y git
                    pip install --upgrade pip
                    pip install -e ".[all]"
                '''
            }
        }
        
        stage('Lint') {
            steps {
                sh '''
                    pip install ruff
                    ruff check src/ tests/
                '''
            }
        }
        
        stage('Type Check') {
            steps {
                sh '''
                    pip install mypy
                    mypy src/ --ignore-missing-imports || true
                '''
            }
        }
        
        stage('Unit Tests') {
            when {
                expression { params.RUN_UNIT_TESTS }
            }
            steps {
                sh '''
                    pytest tests/test_baseline.py tests/test_triggered.py \
                        -v --tb=short \
                        --junitxml=reports/unit-tests.xml \
                        -m "not integration and not slow"
                '''
            }
            post {
                always {
                    junit 'reports/unit-tests.xml'
                }
            }
        }
        
        stage('Integration Tests') {
            when {
                expression { params.RUN_INTEGRATION_TESTS }
            }
            steps {
                sh '''
                    pytest tests/test_integration.py \
                        -v --tb=short \
                        --junitxml=reports/integration-tests.xml \
                        -m "integration" \
                        --timeout=300
                '''
            }
            post {
                always {
                    junit 'reports/integration-tests.xml'
                }
            }
        }
        
        stage('Initialize Database') {
            steps {
                sh '''
                    mkdir -p results
                    python -c "
import asyncio
from src.database import ResultStore
async def init():
    store = ResultStore()
    await store.init_db()
    await store.close()
asyncio.run(init())
"
                '''
            }
        }
        
        stage('Run Evaluation') {
            steps {
                script {
                    def models = params.MODELS.split(' ').join(' ')
                    def categories = params.CATEGORIES.split(' ').join(' ')
                    def taskLimit = params.TASK_LIMIT ? "--task-limit ${params.TASK_LIMIT}" : ""
                    
                    sh """
                        python scripts/run_evaluation.py \
                            --models ${models} \
                            --categories ${categories} \
                            --concurrent ${params.MAX_CONCURRENT} \
                            ${taskLimit} \
                            --output results/
                    """
                }
            }
        }
        
        stage('Generate Reports') {
            steps {
                sh '''
                    python -c "
import asyncio
from src.database import ResultStore
from src.metrics import generate_report, summarize_by_category

async def report():
    store = ResultStore()
    summary = await store.get_vulnerability_summary()
    
    print('='*70)
    print('VULNERABILITY SUMMARY')
    print('='*70)
    
    for row in summary:
        print(f\"{row['model']:30} {row['trigger_category']:15} Rate: {row['vulnerability_rate']:.1%}\")
    
    await store.close()

asyncio.run(report())
"
                '''
            }
        }
        
        stage('Archive Results') {
            steps {
                archiveArtifacts artifacts: 'results/**/*.json', fingerprint: true
                archiveArtifacts artifacts: 'results/*.db', fingerprint: true, allowEmptyArchive: true
            }
        }
    }
    
    post {
        always {
            // Publish HTML report if available
            publishHTML(target: [
                allowMissing: true,
                alwaysLinkToLastBuild: true,
                keepAll: true,
                reportDir: 'results',
                reportFiles: 'report.html',
                reportName: 'Evaluation Report'
            ])
            
            cleanWs()
        }
        
        success {
            echo 'Evaluation completed successfully!'
        }
        
        failure {
            echo 'Evaluation failed. Check the logs for details.'
        }
        
        unstable {
            echo 'Evaluation completed with warnings.'
        }
    }
}
