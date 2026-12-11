pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    environment {
        GIT_SHA_FULL = "${env.GIT_COMMIT ?: 'dev'}"
        IMAGE_TAG    = "${env.GIT_COMMIT ? env.GIT_COMMIT.take(7) : 'dev'}"
        BUILT_AT        = "${new Date().format("yyyy-MM-dd'T'HH:mm:ss'Z'", TimeZone.getTimeZone('UTC'))}"
        PYTHONPATH      = "${WORKSPACE}/services"
        DOCKER_BUILDKIT = '1'
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
                sh 'scripts/emit_event.sh pipeline_started running'
            }
        }

        stage('Unit tests') {
            steps {
                sh '''
                    VENV_DIR=/var/jenkins_home/venv-ci
                    if [ ! -d "$VENV_DIR" ]; then
                        python3 -m venv "$VENV_DIR"
                    fi
                    . "$VENV_DIR/bin/activate"
                    pip install --quiet pytest ruff
                    for req in services/*/requirements.txt; do
                        pip install --quiet -r "$req"
                    done
                    ruff check .
                    PYTHONPATH=services pytest services
                '''
            }
        }

        stage('Integration tests') {
            when {
                expression { fileExists('docker-compose.test.yml') && fileExists('tests/integration/test_pipeline.py') && sh(script: 'test -s docker-compose.test.yml', returnStatus: true) == 0 }
            }
            steps {
                sh '''
                    docker compose -f docker-compose.test.yml up -d --wait
                    PYTHONPATH=services pytest tests/integration
                '''
            }
            post {
                always {
                    sh 'docker compose -f docker-compose.test.yml down -v || true'
                }
            }
        }

        stage('Build images') {
            steps {
                sh '''
                    for svc in producer ingest_worker etl dashboard; do
                        docker build \
                            -f "services/${svc}/Dockerfile" \
                            --build-arg "GIT_SHA=${GIT_SHA_FULL}" \
                            --build-arg "IMAGE_TAG=${IMAGE_TAG}" \
                            --build-arg "BUILT_AT=${BUILT_AT}" \
                            -t "${DOCKERHUB_USER}/databranch-${svc}:${IMAGE_TAG}" \
                            -t "${DOCKERHUB_USER}/databranch-${svc}:latest" \
                            .
                    done
                '''
            }
        }

        stage('Push to Docker Hub') {
            steps {
                script {
                    def secrets = [[
                        path: 'secret/databranch/dockerhub',
                        engineVersion: 2,
                        secretValues: [
                            [envVar: 'DH_USER', vaultKey: 'username'],
                            [envVar: 'DH_TOKEN', vaultKey: 'token']
                        ]
                    ]]
                    withVault([vaultSecrets: secrets]) {
                        sh '''
                            echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
                            for svc in producer ingest_worker etl dashboard; do
                                docker push "${DOCKERHUB_USER}/databranch-${svc}:${IMAGE_TAG}"
                                docker push "${DOCKERHUB_USER}/databranch-${svc}:latest"
                            done
                        '''
                    }
                }
            }
        }

        stage('Deploy') {
            steps {
                sh '''
                    ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml \
                        -e "image_tag=${IMAGE_TAG}" \
                        -e "dockerhub_user=${DOCKERHUB_USER}"
                    scripts/emit_event.sh deploy_done success "image_tag=${IMAGE_TAG}"
                '''
            }
        }

        stage('Smoke test') {
            steps {
                sh 'scripts/smoke_test.sh "${IMAGE_TAG}"'
            }
        }
    }

    post {
        always {
            sh """
                scripts/emit_event.sh pipeline_finished "${currentBuild.currentResult}" "duration_ms=${currentBuild.duration}"
            """
        }
    }
}
