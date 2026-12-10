pipeline {
  agent any
  environment {
    IMAGE = 'rishithmh14/eventhub'
    TAG = "${BUILD_NUMBER}"
  }
  stages {
    stage('Checkout') {
      steps { checkout scm }
    }
    stage('Test') {
      steps {
        bat 'python -m venv venv'
        bat 'venv\\Scripts\\python -m pip install -r requirements.txt'
        bat 'venv\\Scripts\\python -m pytest'
      }
    }
    stage('Docker Build') {
      steps {
        bat 'docker build -t %IMAGE%:%TAG% -t %IMAGE%:latest .'
      }
    }
    stage('Push to Docker Hub') {
      steps {
        withCredentials([usernamePassword(credentialsId: 'dockerhub', usernameVariable: 'DH_USER', passwordVariable: 'DH_PASS')]) {
          bat 'echo %DH_PASS%| docker login -u %DH_USER% --password-stdin'
          bat 'docker push %IMAGE%:%TAG%'
          bat 'docker push %IMAGE%:latest'
        }
      }
    }
    stage('Deploy to Kubernetes') {
      steps {
        script {
          def yaml = readFile('k8s/deployment.yaml').replace('IMAGE_PLACEHOLDER', "${IMAGE}:${TAG}")
          writeFile file: 'k8s/deployment.yaml', text: yaml
        }
        bat 'kubectl apply -f k8s/'
        bat 'kubectl rollout status deployment/eventhub --timeout=120s'
      }
    }
  }
}
