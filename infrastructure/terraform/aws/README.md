# AWS laboratuvar altyapısı

Bu Terraform yapılandırması VPC, alt ağ ve Docker Compose laboratuvarını taşıyabilecek tek bir Amazon Linux 2023 EC2 sunucusu tanımlar. Sunucunun dışarıdan erişime açık portu yoktur. HTTPS çıkışı için genel IPv4 adresi kullanır ve yönetim erişimi AWS Systems Manager Session Manager üzerinden sağlanır. EBS kök diski şifrelidir ve EC2 metadata erişimi IMDSv2 gerektirir.

Varsayılan bölge `eu-central-1`, sunucu tipi `t3.large` ve disk boyutu 40 GiB'dir. Terraform kaynaklarını oluşturmak AWS ücreti doğurabilir. Uygulama konteynerlerinin kurulumu projenin Docker Compose akışına aittir.

## Doğrulama

```sh
terraform -chdir=infrastructure/terraform/aws init -backend=false -input=false -lockfile=readonly
terraform -chdir=infrastructure/terraform/aws fmt -check
terraform -chdir=infrastructure/terraform/aws validate
```

Bu kontroller AWS kimlik bilgisi gerektirmez. AWS hesabında kaynak planlamak için yetkili bir AWS CLI profiliyle `terraform init` ve `terraform plan` çalıştır. Bu modül yerel state kullanır. State dosyasını Git'e ekleme.
