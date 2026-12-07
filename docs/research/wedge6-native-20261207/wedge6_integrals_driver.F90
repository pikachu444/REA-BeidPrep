! SPDX-License-Identifier: AGPL-3.0-or-later
! Small native geometry/mass probe; input and independent oracle are external.
program wedge6_integrals_driver
  use precision_mod, only: WP
  use pyramid8_integrals_mod
  implicit none
  integer :: nodes(8,1), part(1), k, i
  logical :: active(1), valid
  real(WP) :: x(3,6), v(3,6), corners(3,8), vol(1), ni(8,1), mass(8,1), fill(1)
  real(WP) :: mss(8,1), partsav(20,1), rhocp(1), mcps(8,1), a(3), b(3), m, moments(13)
  read(*,*) nodes(:,1)
  do k=1,6
    read(*,*) x(:,k)
  enddo
  do k=1,6
    read(*,*) v(:,k)
  enddo
  active(1)=is_wedge8(nodes(:,1))
  do k=1,8
    corners(:,k)=x(:,nodes(k,1))
  enddo
  call pyramid8_integrals(corners,vol(1),ni(:,1),valid)
  write(*,*) active(1),valid
  write(*,'(*(es25.16,1x))') vol(1),ni(:,1)
  if (.not.active(1).or..not.valid) stop
  fill=.3_WP; rhocp=4.5_WP; part=1
  mass=ni*(2.75_WP*fill(1))
  m=2.75_WP*fill(1)*vol(1)/8._WP
  mss=m; partsav=0._WP; mcps=fill(1)*rhocp(1)*vol(1)/8._WP
  do k=1,8
    i=nodes(k,1); a=x(:,i); b=v(:,i)
    partsav(1,1)=partsav(1,1)+m
    partsav(2:4,1)=partsav(2:4,1)+m*a
    partsav(5:7,1)=partsav(5:7,1)+m*[a(2)**2+a(3)**2,a(3)**2+a(1)**2,a(1)**2+a(2)**2]
    partsav(8:10,1)=partsav(8:10,1)-m*[a(1)*a(2),a(2)*a(3),a(3)*a(1)]
    partsav(11:13,1)=partsav(11:13,1)+m*b
    partsav(14,1)=partsav(14,1)+.5_WP*m*sum(b*b)
  enddo
  call pyramid8_reweight_mass(1,active,nodes,ni,mass,fill,x,v,part,mss,partsav,-1,rhocp,mcps)
  call brick8_mass_moments(nodes(:,1),ni(:,1)/vol(1),x,v,moments(1),moments(2),moments(3),moments(4), &
                          moments(5),moments(6),moments(7),moments(8),moments(9),moments(10), &
                          moments(11),moments(12),moments(13))
  write(*,'(*(es25.16,1x))') mss(:,1)
  write(*,'(*(es25.16,1x))') partsav(:,1)
  write(*,'(*(es25.16,1x))') mcps(:,1)
  write(*,'(*(es25.16,1x))') moments
end program
