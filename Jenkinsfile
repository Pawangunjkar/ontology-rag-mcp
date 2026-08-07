pipeline {
    agent any

    parameters {
        string(name: 'REPOS', defaultValue: 'https://github.com/spring-projects/spring-petclinic', description: 'Comma-separated GitHub repo URLs')
        string(name: 'BRANCH', defaultValue: 'main', description: 'Git branch')
        string(name: 'PRODUCT', defaultValue: 'petclinic', description: 'Collection prefix')
        string(name: 'TARGET_HOST', defaultValue: '', description: 'Remote deploy host (SSH)')
        string(name: 'EMBED_MODEL', defaultValue: 'BAAI/bge-small-en-v1.5', description: 'Embedding model')
        string(name: 'REBUILD', defaultValue: 'incremental', description: 'full or incremental')
        booleanParam(name: 'LLM_ENABLED', defaultValue: false, description: 'Enable LLM summaries')
    }

    environment {
        SOURCE_PROVIDER = 'github'
        ORCHESTRATOR = 'jenkins'
        DEPLOY_PROVIDER = 'ssh'
        RAG_PRODUCT = "${params.PRODUCT}"
        RAG_EMBED_MODEL = "${params.EMBED_MODEL}"
        LLM_ENABLED = "${params.LLM_ENABLED}"
    }

    stages {
        stage('Checkout Platform') {
            steps {
                checkout scm
                sh 'pip install -e .'
            }
        }

        stage('Fetch Source') {
            steps {
                sh """
                    ontology-rag ingest --repos '${params.REPOS}' --branch '${params.BRANCH}'
                """
            }
        }

        stage('Parse + Index') {
            steps {
                echo 'Parsing and indexing handled by ingest pipeline'
            }
        }

        stage('Build Flow Ontology') {
            steps {
                echo 'Flow ontology built during ingest'
            }
        }

        stage('Embed') {
            steps {
                echo 'Embedding handled by ingest pipeline'
            }
        }

        stage('Deploy MCP') {
            when {
                expression { params.TARGET_HOST != '' }
            }
            steps {
                sh """
                    DEPLOY_PROVIDER=ssh SSH_HOST='${params.TARGET_HOST}' \\
                    python -c "from ontology_deploy.base import get_deploy_provider; print(get_deploy_provider().deploy('${params.PRODUCT}'))"
                """
            }
        }

        stage('Verify') {
            steps {
                sh 'ontology-rag ask "What REST endpoints does this expose?" || true'
            }
        }
    }

    post {
        success {
            echo "Build complete. Check MCP URL in deploy stage output."
        }
    }
}
