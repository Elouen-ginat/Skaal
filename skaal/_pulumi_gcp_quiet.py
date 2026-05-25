"""Selected GCP Pulumi resources without noisy package-level imports.

`pulumi_gcp` 9.23+ ships generated `storage.__init__` and `bigquery.__init__`
modules that eagerly import deprecated compatibility aliases. Skaal only needs
four concrete resource types from those packages, so this module defines thin
Pulumi wrappers with the same provider tokens and the small output surface the
codebase actually reads.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

import pulumi


def _pulumi_get(resource: object, name: str) -> Any:
    getter = cast(Callable[[object, str], Any], pulumi.__dict__["get"])
    return getter(resource, name)


@pulumi.type_token("gcp:storage/bucket:Bucket")
class Bucket(pulumi.CustomResource):
    """Minimal `gcp:storage/bucket:Bucket` wrapper used by Skaal."""

    @property
    @pulumi.getter
    def name(self) -> pulumi.Output[str]:
        return cast(pulumi.Output[str], _pulumi_get(self, "name"))

    @property
    @pulumi.getter
    def project(self) -> pulumi.Output[str]:
        return cast(pulumi.Output[str], _pulumi_get(self, "project"))

    def __init__(
        self,
        resource_name: str,
        *,
        location: pulumi.Input[str],
        storage_class: pulumi.Input[str] | None = None,
        uniform_bucket_level_access: pulumi.Input[bool] | None = None,
        force_destroy: pulumi.Input[bool] | None = None,
        labels: pulumi.Input[Mapping[str, pulumi.Input[str]]] | None = None,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        props: dict[str, Any] = {
            "location": location,
            "name": None,
            "project": None,
        }
        if storage_class is not None:
            props["storageClass"] = storage_class
        if uniform_bucket_level_access is not None:
            props["uniformBucketLevelAccess"] = uniform_bucket_level_access
        if force_destroy is not None:
            props["forceDestroy"] = force_destroy
        if labels is not None:
            props["labels"] = labels
        super().__init__("gcp:storage/bucket:Bucket", resource_name, props, opts)


@pulumi.type_token("gcp:storage/bucketIAMMember:BucketIAMMember")
class BucketIAMMember(pulumi.CustomResource):
    """Minimal `gcp:storage/bucketIAMMember:BucketIAMMember` wrapper."""

    def __init__(
        self,
        resource_name: str,
        *,
        bucket: pulumi.Input[str],
        role: pulumi.Input[str],
        member: pulumi.Input[str],
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        props = {"bucket": bucket, "role": role, "member": member}
        super().__init__("gcp:storage/bucketIAMMember:BucketIAMMember", resource_name, props, opts)


@pulumi.type_token("gcp:bigquery/dataset:Dataset")
class Dataset(pulumi.CustomResource):
    """Minimal `gcp:bigquery/dataset:Dataset` wrapper used by Skaal."""

    @property
    @pulumi.getter(name="datasetId")
    def dataset_id(self) -> pulumi.Output[str]:
        return cast(pulumi.Output[str], _pulumi_get(self, "datasetId"))

    @property
    @pulumi.getter
    def project(self) -> pulumi.Output[str]:
        return cast(pulumi.Output[str], _pulumi_get(self, "project"))

    def __init__(
        self,
        resource_name: str,
        *,
        dataset_id: pulumi.Input[str],
        location: pulumi.Input[str] | None = None,
        delete_contents_on_destroy: pulumi.Input[bool] | None = None,
        labels: pulumi.Input[Mapping[str, pulumi.Input[str]]] | None = None,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        props: dict[str, Any] = {"datasetId": dataset_id, "project": None}
        if location is not None:
            props["location"] = location
        if delete_contents_on_destroy is not None:
            props["deleteContentsOnDestroy"] = delete_contents_on_destroy
        if labels is not None:
            props["labels"] = labels
        super().__init__("gcp:bigquery/dataset:Dataset", resource_name, props, opts)


@pulumi.type_token("gcp:bigquery/datasetIamMember:DatasetIamMember")
class DatasetIamMember(pulumi.CustomResource):
    """Minimal `gcp:bigquery/datasetIamMember:DatasetIamMember` wrapper."""

    def __init__(
        self,
        resource_name: str,
        *,
        dataset_id: pulumi.Input[str],
        role: pulumi.Input[str],
        member: pulumi.Input[str],
        project: pulumi.Input[str] | None = None,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        props: dict[str, Any] = {
            "datasetId": dataset_id,
            "role": role,
            "member": member,
        }
        if project is not None:
            props["project"] = project
        super().__init__(
            "gcp:bigquery/datasetIamMember:DatasetIamMember",
            resource_name,
            props,
            opts,
        )


__all__ = ["Bucket", "BucketIAMMember", "Dataset", "DatasetIamMember"]
