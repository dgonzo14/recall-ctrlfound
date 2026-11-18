from pathlib import Path

import yaml


K8S_DIR = Path(__file__).parents[1] / "k8s"


def load_resources() -> list[dict]:
    resources = []
    for path in sorted(K8S_DIR.glob("*.yaml")):
        resources.extend(document for document in yaml.safe_load_all(path.read_text()) if document)
    return resources


def resources_by_kind(kind: str) -> dict[str, dict]:
    return {
        resource["metadata"]["name"]: resource
        for resource in load_resources()
        if resource.get("kind") == kind
    }


def test_config_matches_the_container_contract_without_aws_credentials():
    config = resources_by_kind("ConfigMap")["recall-config"]

    assert config["data"] == {
        "QDRANT_URL": "http://qdrant:6333",
        "QDRANT_COLLECTION": "recall_course_notes_v1",
        "UPLOAD_DIR": "/data/uploads",
        "MODEL_CACHE": "/models",
        "HF_HOME": "/models",
    }
    assert not any(
        key.startswith("AWS_")
        for resource in load_resources()
        for key in resource.get("data", {})
    )


def test_each_stateful_directory_has_its_own_portable_claim():
    claims = resources_by_kind("PersistentVolumeClaim")

    assert set(claims) == {"recall-uploads", "recall-model-cache", "qdrant-data"}
    assert {
        name: claim["spec"]["resources"]["requests"]["storage"]
        for name, claim in claims.items()
    } == {
        "recall-uploads": "5Gi",
        "recall-model-cache": "5Gi",
        "qdrant-data": "10Gi",
    }
    assert all(claim["spec"]["accessModes"] == ["ReadWriteOnce"] for claim in claims.values())
    assert all("storageClassName" not in claim["spec"] for claim in claims.values())


def test_qdrant_is_an_internal_single_replica_stateful_service():
    service = resources_by_kind("Service")["qdrant"]
    stateful_set = resources_by_kind("StatefulSet")["qdrant"]

    assert service["spec"]["clusterIP"] == "None"
    assert service["spec"]["selector"] == {"app": "qdrant"}
    assert service["spec"]["ports"] == [{"name": "http", "port": 6333, "targetPort": 6333}]
    assert service["spec"].get("type", "ClusterIP") != "LoadBalancer"
    assert all("nodePort" not in port for port in service["spec"]["ports"])

    assert stateful_set["spec"]["replicas"] == 1
    assert stateful_set["spec"]["serviceName"] == "qdrant"
    template = stateful_set["spec"]["template"]
    assert template["metadata"]["labels"] == {"app": "qdrant"}
    container = template["spec"]["containers"][0]
    assert container["image"] == "qdrant/qdrant:v1.15.1"
    assert container["ports"] == [{"name": "http", "containerPort": 6333}]
    assert container["volumeMounts"] == [{"name": "data", "mountPath": "/qdrant/storage"}]
    assert container["readinessProbe"]["tcpSocket"] == {"port": 6333}
    assert container["livenessProbe"]["tcpSocket"] == {"port": 6333}
    assert template["spec"]["volumes"] == [
        {"name": "data", "persistentVolumeClaim": {"claimName": "qdrant-data"}}
    ]


def test_recall_api_uses_internal_service_persistent_data_and_safe_probes():
    service = resources_by_kind("Service")["recall-api"]
    deployment = resources_by_kind("Deployment")["recall-api"]

    assert service["spec"]["selector"] == {"app": "recall-api"}
    assert service["spec"]["ports"] == [{"name": "http", "port": 8000, "targetPort": 8000}]
    assert service["spec"].get("type", "ClusterIP") == "ClusterIP"
    assert all("nodePort" not in port for port in service["spec"]["ports"])

    assert deployment["spec"]["replicas"] == 1
    template = deployment["spec"]["template"]
    assert template["metadata"]["labels"] == {"app": "recall-api"}
    container = template["spec"]["containers"][0]
    assert container["image"] == "recall-api:local"
    assert container["imagePullPolicy"] == "IfNotPresent"
    assert container["ports"] == [{"name": "http", "containerPort": 8000}]
    assert container["envFrom"] == [{"configMapRef": {"name": "recall-config"}}]
    assert container["volumeMounts"] == [
        {"name": "uploads", "mountPath": "/data/uploads"},
        {"name": "model-cache", "mountPath": "/models"},
    ]
    assert template["spec"]["volumes"] == [
        {"name": "uploads", "persistentVolumeClaim": {"claimName": "recall-uploads"}},
        {"name": "model-cache", "persistentVolumeClaim": {"claimName": "recall-model-cache"}},
    ]

    startup = container["startupProbe"]
    readiness = container["readinessProbe"]
    liveness = container["livenessProbe"]
    assert startup["httpGet"] == {"path": "/health", "port": 8000}
    assert startup["failureThreshold"] * startup["periodSeconds"] >= 600
    assert readiness["httpGet"] == {"path": "/health", "port": 8000}
    assert liveness["tcpSocket"] == {"port": 8000}


def test_kustomize_bundle_includes_a_cli_job_that_waits_for_the_api():
    kustomization = next(resource for resource in load_resources() if resource.get("kind") == "Kustomization")
    job = resources_by_kind("Job")["recall-smoke"]

    assert kustomization["resources"] == [
        "00-config.yaml",
        "01-storage.yaml",
        "02-qdrant.yaml",
        "03-api.yaml",
        "04-smoke-job.yaml",
    ]
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "recall-cli:local"
    assert container["imagePullPolicy"] == "IfNotPresent"
    assert container["env"] == [{"name": "API_URL", "value": "http://recall-api:8000"}]
    assert container["args"] == ["--wait", "600", "demo", "--top-k", "1"]
    assert job["spec"]["backoffLimit"] == 2
    assert job["spec"]["activeDeadlineSeconds"] == 700
    assert job["spec"]["template"]["spec"]["restartPolicy"] == "Never"
